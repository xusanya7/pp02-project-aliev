import logging
import shutil
from uuid import uuid4
from decimal import Decimal
from pathlib import Path

import psycopg
from PySide6.QtCore import QLibraryInfo, QSignalBlocker, Qt, QTranslator, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton, QStyle,
    QScrollArea, QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem, QHeaderView, QVBoxLayout, QWidget,
)

from .database import ORDER_STATUSES, STATUS_LABELS, DatabaseUnavailable, OrderLine, StockError
from .discount import DISCOUNT_PERCENT, calculate_discount, calculate_price, discount_color


from .resource_utils import resource_path, image_folder


RESOURCES = resource_path('.').resolve()
LOGGER = logging.getLogger(__name__)
ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter
LOW_STOCK_LIMIT = 3
CARD_BORDER = '#70B2AF'
HOVER_BORDER = '#145F5A'
HOVER_DURATION_MS = 160
PRICE_PRECISION = Decimal('0.01')
STYLE = """
QMainWindow, QScrollArea, QWidget#catalog, QWidget#catalogContents, QWidget#overview, QWidget#loginWindow, QDialog { background: #FFFFFF; color: #000000; }
QWidget#catalog_header { background: #D2F6E7; border-radius: 6px; }
QLabel { color: #000000; font: 14px Calibri; }
QTableWidget { color: #141c1f; background: white; alternate-background-color: #edf9f5;
               gridline-color: #c4dfda; selection-background-color: #a7dfd7; selection-color: black; }
QHeaderView::section { color: #123936; background: #d2f6e7; padding: 6px; border: 0; }
QLabel#heading { font-size: 24px; font-weight: bold; }
QLabel#productName, QLabel#price { font-weight: bold; font-size: 17px; }
QLabel#discount { color: #175150; }
QLabel#catalog_status { color: #9a3412; padding: 3px; }
QMessageBox { background: white; }
QPushButton { color: #000000; background: #D2F6E7; border: 1px solid #70b2af; padding: 6px 11px; border-radius: 4px; }
QPushButton:hover { background: #bce7d7; }
QPushButton[primary="true"] { background: #70B2AF; }
QPushButton:disabled { color: #555555; background: #E8EEF0; }
QFrame#card { border: 1px solid #70b2af; border-radius: 6px; background: #FFFFFF; }
QFrame#card[lowStock="true"] { background: #ff8080; }
QFrame#card[lessonOutOfStock="true"] { background: #ADD8E6; }
QSpinBox, QSpinBox QLineEdit, QComboBox, QLineEdit { color: #000000; background: #D2F6E7; border: 1px solid #70b2af; padding: 5px 10px; }
QLineEdit#search_input { background: #FFFFFF; }
QComboBox QAbstractItemView { color: #141c1f; background: white; selection-background-color: #d2f6e7; selection-color: #141c1f; }
"""

def configure_application(app):
    """Применить общий стиль, шрифт и иконку ко всем окнам."""
    app.setApplicationName('PP02')
    translator = QTranslator(app)
    if translator.load('qtbase_ru', QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)
    app.setFont(QFont('Calibri'))
    app.setWindowIcon(QIcon(str(RESOURCES / 'icon.ico')))
    app.setStyleSheet(STYLE)


def load_product_image(image_name, resources=RESOURCES):
    """Загрузить фотографию или вернуть готовую заглушку."""
    if image_name:
        path = Path(image_name)
        photo = resources / 'Images' / image_name if path.name == image_name else Path()
        if path.is_absolute() and not path.drive.startswith('\\'):
            try:
                if path.parent == image_folder() and not path.is_symlink():
                    photo = path
            except OSError:
                pass
        if photo.is_file():
            pixmap = QPixmap(str(photo))
            if not pixmap.isNull():
                return pixmap, False
    if image_name:
        LOGGER.warning('Фото недоступно (%s). Используется picture.png.', image_name)
    return QPixmap(str(resources / 'picture.png')), True


def deletion_warning(parent, error, entity):
    messages = {
        'order_items_order_fk': 'Заказ нельзя удалить: в нём есть позиции.',
        'order_items_stock_fk': 'Товар нельзя удалить: он есть в заказах.',
    }
    message = messages.get(error.diag.constraint_name, f'{entity} нельзя удалить: есть связанные записи.')
    QMessageBox.warning(parent, 'Удаление', message)


class ProductCard(QDialog):
    """Модальная карточка использует уже загруженные сведения каталога."""

    def __init__(self, product_id, parent=None):
        super().__init__(parent)
        self.product_id = product_id
        self.db = parent.db if parent is not None else None
        self.setWindowTitle('Карточка товара')
        self.setMinimumWidth(410)
        self.setup_ui()

        self.load_product()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(QLabel(f'Карточка товара   ·   ID {self.product_id}'))
        self.image_label = QLabel(alignment=ALIGN_CENTER)
        self.name_label = QLabel()
        self.name_label.setObjectName('heading')
        self.description_label = QLabel()
        self.price_label = QLabel()
        self.price_label.setObjectName('price')
        for label in (self.image_label, self.name_label, self.description_label, self.price_label):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        self.upload_button = QPushButton('Загрузить изображение')
        self.upload_button.clicked.connect(self.load_image)
        self.upload_button.setVisible(getattr(self.parent(), 'role_id', None) == 1)
        layout.addWidget(self.upload_button)
        self.delete_button = QPushButton('Удалить')
        self.delete_button.setVisible(getattr(self.parent(), 'role_id', None) == 1)
        self.delete_button.clicked.connect(self.delete_product)
        layout.addWidget(self.delete_button)
        self.size_combo = self.variant_combo = QComboBox()
        self.variant_combo.setAccessibleName('Вариант товара')
        self.variant_combo.currentIndexChanged.connect(self.update_variant)
        layout.addWidget(self.variant_combo)
        line = QHBoxLayout()
        line.addWidget(QLabel('Количество'))
        self.quantity_spin = QSpinBox()
        self.quantity_spin.setSuffix(' шт.')
        line.addWidget(self.quantity_spin)
        self.stock_label = QLabel()
        line.addWidget(self.stock_label)
        layout.addLayout(line)
        actions = QHBoxLayout()
        self.add_button = QPushButton('В корзину')
        self.add_button.setProperty('primary', True)
        self.add_button.setVisible(getattr(self.parent(), 'role_id', None) == 3)
        self.add_button.clicked.connect(self.add_selected_to_cart)
        close = QPushButton('Закрыть')
        close.clicked.connect(self.reject)
        actions.addWidget(self.add_button, 1)
        actions.addWidget(close)
        layout.addLayout(actions)

    def load_product(self):
        self.variant_combo.clear()
        self.product = None
        self.upload_button.setEnabled(False)
        self.delete_button.setEnabled(False)
        self.image_label.clear()
        self.description_label.clear()
        self.update_variant()
        try:
            rows = self.db.get_product_details(self.product_id) if self.db else []
        except (DatabaseUnavailable, psycopg.Error):
            self.name_label.setText('Не удалось загрузить товар')
            return
        if not rows:
            self.name_label.setText('Товар не найден')
            return
        name, description, image = rows[0][:3]
        self.upload_button.setEnabled(True)
        self.delete_button.setEnabled(True)
        self.product = dict(name=name, image_name=image)
        self.name_label.setText(name)
        self.description_label.setText((description or 'Описание отсутствует').replace('шт..', 'шт.'))
        self.show_photo(image)
        for _, _, _, stock_id, variant_id, label, amount, price, discounted in rows:
            if stock_id is not None:
                self.variant_combo.addItem(label, dict(
                    stock_item_id=stock_id, variant_id=variant_id, quantity=amount,
                    price=calculate_price(price, DISCOUNT_PERCENT if discounted else 0)
                ))

    def delete_product(self):
        if not self.product or getattr(self.parent(), 'role_id', None) != 1:
            return
        answer = QMessageBox.question(
            self, 'Удаление',
            f"Удалить «{self.product['name']}» (ID {self.product_id}) и все его складские варианты?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            deleted = self.db.delete_product(self.product_id)
        except psycopg.errors.ForeignKeyViolation as error:
            deletion_warning(self, error, 'Товар')
            return
        except (DatabaseUnavailable, psycopg.Error):
            QMessageBox.critical(self, 'Удаление', 'Не удалось удалить товар. Проверьте подключение к базе.')
            return
        QMessageBox.information(self, 'Удаление', 'Товар удалён.' if deleted else 'Товар уже отсутствует.')
        self.accept()  # После закрытия open_product_card обновит каталог.

    def load_image(self):
        if not self.product or not self.db or getattr(self.parent(), 'role_id', None) != 1:
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, 'Выберите изображение', '', 'Изображения (*.png *.jpg *.jpeg)'
        )
        if not filename:
            return
        source = Path(filename)
        if source.suffix.lower() not in {'.png', '.jpg', '.jpeg'} or QPixmap(filename).isNull():
            QMessageBox.warning(self, 'Изображение', 'Выберите исправный файл PNG или JPEG.')
            return
        target = None
        try:
            folder = image_folder()
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / (uuid4().hex + source.suffix.lower())
            shutil.copy2(source, target)
            if QPixmap(str(target)).isNull():
                raise ValueError('Повреждённая копия')
            updated = self.db.execute_update(
                'UPDATE public.products SET image_name = %s WHERE product_id = %s',
                (str(target), self.product_id),
            )
            if updated != 1:
                raise ValueError('Товар не найден')
        except (OSError, DatabaseUnavailable, psycopg.Error, ValueError):
            if target:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    LOGGER.warning('Не удалось удалить копию изображения')
            QMessageBox.critical(self, 'Изображение', 'Не удалось сохранить фотографию товара.')
            return
        self.product['image_name'] = str(target)
        self.show_photo(str(target))

    def show_photo(self, image):
        photo, fallback = load_product_image(image)
        self.image_label.setProperty('fallback', fallback)
        if photo.isNull():
            self.image_label.setText('Фото недоступно')
        else:
            self.image_label.setPixmap(photo.scaled(
                320, 190, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            ))

    def update_variant(self):
        variant = self.variant_combo.currentData()
        limit = variant['quantity'] if variant else 0
        self.price_label.setText(f"{variant['price']:.2f} ₽" if variant else 'Нет вариантов')
        self.quantity_spin.setRange(int(limit > 0), limit)
        self.quantity_spin.setEnabled(limit > 0)
        self.add_button.setEnabled(limit > 0 and getattr(self.parent(), 'role_id', None) == 3)
        self.stock_label.setText(f'В наличии {limit} шт.' if limit else 'Нет в наличии')

    def add_selected_to_cart(self):
        variant = self.variant_combo.currentData()
        if variant and self.add_button.isEnabled() and self.parent().add_to_cart(
            self.product_id, self.product['name'], self.variant_combo.currentText(),
            variant, self.quantity_spin.value()
        ):
            self.accept()


class CatalogTile(QFrame):
    def __init__(self):
        """Подготовить плавное изменение цвета рамки карточки."""
        super().__init__()
        self.border_color = QColor(CARD_BORDER)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(HOVER_DURATION_MS)
        self.animation.valueChanged.connect(self.update_border)

    def update_border(self, color):
        """Обновить цвет рамки на текущем шаге анимации."""
        self.border_color = color
        self.setStyleSheet(f'QFrame#card {{ border-color: {color.name()}; }}')

    def animate_border(self, target):
        """Запустить переход от текущего цвета рамки к целевому."""
        self.animation.stop()
        self.animation.setStartValue(self.border_color)
        self.animation.setEndValue(QColor(target))
        self.animation.start()

    def enterEvent(self, event):
        """Запустить подсветку рамки при наведении мыши."""
        self.animate_border(HOVER_BORDER)
        super().enterEvent(event)

    def leaveEvent(self, event):
        """Вернуть обычную рамку после ухода указателя."""
        self.animate_border(CARD_BORDER)
        super().leaveEvent(event)


def create_card(product, *, highlight_price=False, training_price=None, stock_lesson=False, order=None, details_action=None,
                open_card=None):
    """Отрисовать карточку и состояние доступности конкретной модели."""
    card = CatalogTile()
    card.setObjectName('card')
    sold_out = product.quantity == 0
    card.setProperty('lessonOutOfStock', stock_lesson and sold_out)
    card.setProperty('lowStock', not stock_lesson and product.quantity <= LOW_STOCK_LIMIT)
    layout = QHBoxLayout(card)
    layout.setContentsMargins(12, 9, 12, 9)

    image = QLabel(alignment=ALIGN_CENTER)
    image.setFixedSize(100, 100)
    pixmap, fallback = load_product_image(product.image_name)
    if pixmap.isNull():
        image.setText('Фото недоступно')
    else:
        image.setPixmap(pixmap.scaled(100, 100, Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation))
    image.setToolTip('Заглушка picture.png' if fallback else product.image_name)
    image.setProperty('fallback', fallback)
    layout.addWidget(image)

    details = QVBoxLayout()
    title = QLabel(f'{product.manufacturer} | {product.name}')
    title.setObjectName('productName')
    details.addWidget(title)
    details.addWidget(QLabel(f'Категория\u00a0{product.category}'))
    stock = QLabel('Нет в наличии (0 шт.)' if sold_out else f'В наличии\u00a0{product.quantity} шт.')
    stock.setObjectName('totalStock')
    details.addWidget(stock)
    composition = QLabel(f'Состав\u00a0{product.composition}')
    composition.setWordWrap(True)
    details.addWidget(composition)
    layout.addLayout(details, 1)

    prices = QVBoxLayout()
    prices.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    # В учебном режиме отсутствие товара всегда важнее зелёной цены.
    add_price_labels(prices, product, highlight_price, training_price, stock_lesson and sold_out)
    if open_card is not None:
        product_button = QPushButton('Карточка')
        product_button.setObjectName('openCard')
        product_button.clicked.connect(lambda checked=False, pid=product.product_id: open_card(pid))
        prices.addWidget(product_button)
    if details_action is not None:
        more = QPushButton('Подробнее')
        more.setObjectName('details')
        more.clicked.connect(lambda: details_action(product))
        prices.addWidget(more)
    if order is not None:
        order_button = QPushButton('Остатки')
        order_button.setProperty('primary', True)
        order_button.setObjectName('productOrder')
        order_button.setEnabled(not sold_out)
        order_button.clicked.connect(lambda: order(product))
        prices.addWidget(order_button)
    layout.addLayout(prices)
    return card


def add_price_labels(layout, product, highlight_price=False, training_price=None, stock_priority=False):
    """Показать базовую и итоговую стоимость с учётом правила скидки."""
    old_label = QLabel()
    old_label.setObjectName('oldPrice')
    old_label.setStyleSheet('color: #C62828;')
    old_label.hide()
    layout.addWidget(old_label)

    final_label = QLabel('Цена уточняется')
    final_label.setObjectName('price')
    final_label.setStyleSheet('color: black; font-weight: bold;')
    layout.addWidget(final_label)
    if product.base_price is None:
        return

    # Скидка действует только для моделей без заказов за предыдущий календарный месяц.
    percent = DISCOUNT_PERCENT if product.recent_orders == 0 else 0
    final_price = training_price if training_price is not None else calculate_price(product.base_price, percent)
    # Округление до копеек не должно менять процент на ценнике.
    discount = Decimal(percent) if training_price is None else calculate_discount(product.base_price, final_price)
    color = None if stock_priority else discount_color(discount)
    final_label.setText(f'{final_price:.2f} ₽')
    if highlight_price and color:
        final_label.setStyleSheet(f'color: {color}; font-weight: bold;')
    if discount > 0:
        old_label.setText(f'<s>{product.base_price:.2f} ₽</s>')
        old_label.show()
        badge = QLabel(f'−{discount.quantize(PRICE_PRECISION).normalize():f}%')
        badge.setObjectName('discount')
        badge.setStyleSheet(f'color: {color or "#175150"}; font-weight: bold;')
        layout.addWidget(badge)


class AddOrderDialog(QDialog):
    def __init__(self, db, parent, order_id=None):
        super().__init__(parent)
        self.db = db
        self.order_id = order_id
        self.setWindowTitle('Добавить заказ')
        self.setMinimumWidth(420)
        self.setup_ui()

    def setup_ui(self):
        if self.order_id is not None:
            self.setup_items()
            return
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        heading = QLabel('Добавить заказ')
        heading.setObjectName('heading')
        layout.addWidget(heading)
        self.client_combo = QComboBox()
        self.client_combo.setPlaceholderText('Выберите клиента')
        self.status_combo = QComboBox()
        for code, label in ORDER_STATUSES.items():
            self.status_combo.addItem(label, code)
        self.status_combo.setCurrentIndex(0)
        self.status_combo.setToolTip('Статус будет виден в списке заказов')
        for label, field in [('Клиент', self.client_combo), ('Статус', self.status_combo)]:
            field.setAccessibleName(label)
            layout.addWidget(QLabel(label))
            layout.addWidget(field)
        actions = QHBoxLayout()
        self.cancel_button = QPushButton('Отмена')
        self.cancel_button.clicked.connect(self.reject)
        self.save_button = QPushButton('Сохранить')
        self.save_button.setProperty('primary', True)
        self.save_button.clicked.connect(self.save_order)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.save_button)
        layout.addLayout(actions)
        self.save_button.setEnabled(False)
        if self.parent().role_id in (1, 2):
            for user_id, name in self.db.get_clients():
                self.client_combo.addItem(f'{name} · ID {user_id}', user_id)
        self.client_combo.setCurrentIndex(-1)
        self.client_combo.currentIndexChanged.connect(self.update_save_button)
        if not self.client_combo.count():
            self.client_combo.setPlaceholderText('Нет доступных клиентов')

    def setup_items(self):
        self.setWindowTitle('Добавить товар')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        heading = QLabel(f'Товары заказа № {self.order_id}')
        heading.setObjectName('heading')
        layout.addWidget(heading)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText('Поиск...')
        self.search_input.setClearButtonEnabled(True)
        self.product_combo = QComboBox()
        self.size_combo = QComboBox()
        self.quantity_spin = QSpinBox()
        self.quantity_spin.setSuffix(' шт.')
        for text, widget in [('Поиск по каталогу', self.search_input), ('Товар', self.product_combo),
                             ('Вариант', self.size_combo), ('Количество', self.quantity_spin)]:
            layout.addWidget(QLabel(text))
            widget.setAccessibleName(text)
            layout.addWidget(widget)
        self.price_label = QLabel()
        self.price_label.setObjectName('price')
        layout.addWidget(self.price_label)
        actions = QHBoxLayout()
        done = QPushButton('Готово')
        done.clicked.connect(self.accept)
        self.add_button = QPushButton('Добавить в заказ')
        self.add_button.setProperty('primary', True)
        self.add_button.setDefault(True)
        actions.addWidget(done)
        actions.addWidget(self.add_button)
        layout.addLayout(actions)
        self.search_input.textChanged.connect(self.load_products)
        self.product_combo.currentIndexChanged.connect(self.load_variants)
        self.size_combo.currentIndexChanged.connect(self.update_quantity)
        self.quantity_spin.valueChanged.connect(self.update_price)
        self.add_button.clicked.connect(self.add_item_to_order)
        self.load_products()

    def load_products(self):
        self.product_combo.clear()
        if self.parent().role_id not in (1, 2):
            return
        try:
            products = self.db.get_products(search=self.search_input.text().strip())
        except (DatabaseUnavailable, psycopg.Error):
            self.price_label.setText('Каталог недоступен')
            self.add_button.setEnabled(False)
            return
        self.product_combo.setPlaceholderText('Ничего не найдено')
        with QSignalBlocker(self.product_combo):
            for product in products:
                self.product_combo.addItem(f'{product.name} · {product.manufacturer}', product.product_id)
            self.product_combo.setCurrentIndex(0 if products else -1)
        self.load_variants()

    def load_variants(self):
        product_id = self.product_combo.currentData()
        with QSignalBlocker(self.size_combo):
            self.size_combo.clear()
            if product_id is not None:
                try:
                    rows = self.db.get_product_details(product_id)
                except (DatabaseUnavailable, psycopg.Error):
                    self.update_quantity()
                    self.price_label.setText('Не удалось загрузить варианты')
                    return
                for _, _, _, stock_id, variant_id, label, amount, price, discounted in rows:
                    if stock_id is not None:
                        unit = calculate_price(price, DISCOUNT_PERCENT if discounted else 0)
                        self.size_combo.addItem(label, OrderLine(product_id, variant_id, stock_id, amount, unit))
        self.update_quantity()

    def update_quantity(self):
        option = self.size_combo.currentData()
        limit = option.quantity if option else 0
        self.quantity_spin.setRange(int(limit > 0), limit)
        self.quantity_spin.setValue(1 if limit else 0)
        self.quantity_spin.setEnabled(limit > 0)
        self.add_button.setEnabled(limit > 0)
        self.update_price()

    def update_price(self):
        option = self.size_combo.currentData()
        if option and option.quantity:
            total = option.price * self.quantity_spin.value()
            self.price_label.setText(f'В наличии {option.quantity} шт.   ·   Сумма {total:.2f} ₽')
        else:
            self.price_label.setText('Нет в наличии' if option else 'Нет доступных вариантов')

    def add_item_to_order(self):
        option = self.size_combo.currentData()
        if self.parent().role_id not in (1, 2) or not self.order_id or not option or not option.quantity:
            return
        line = option._replace(quantity=self.quantity_spin.value())
        try:
            self.db.add_order_item(self.order_id, line)
        except StockError as error:
            QMessageBox.warning(self, 'Остатки', str(error))
        except (DatabaseUnavailable, psycopg.Error, ValueError):
            QMessageBox.critical(self, 'Ошибка', 'Не удалось сохранить позицию заказа.')
            return
        else:
            QMessageBox.information(self, 'Заказы', 'Товар добавлен в заказ.')
        self.load_variants()
        index = next((i for i in range(self.size_combo.count())
                      if self.size_combo.itemData(i).stock_item_id == line.stock_item_id), -1)
        self.size_combo.setCurrentIndex(index)

    def update_save_button(self):
        self.save_button.setEnabled(self.client_combo.currentData() is not None)

    def save_order(self):
        client = self.client_combo.currentData()
        status = self.status_combo.currentData()
        if self.parent().role_id not in (1, 2) or not client or status not in ORDER_STATUSES or self.order_id:
            return
        try:
            self.order_id = self.db.create_order(client, status)
        except (DatabaseUnavailable, psycopg.Error, ValueError):
            QMessageBox.critical(self, 'Ошибка', 'Заказ не сохранён. Проверьте клиента и подключение к базе.')
            return
        QMessageBox.information(self, 'Заказы', f'Заказ добавлен. Номер заказа: {self.order_id}.')
        self.accept()


ORDER_ERRORS = (DatabaseUnavailable, psycopg.Error, ValueError, PermissionError)


class EditOrderDialog(QDialog):
    def __init__(self, db, parent, order_id):
        super().__init__(parent)
        if parent.role_id != 1 or not order_id:
            raise PermissionError('Выберите заказ под учётной записью администратора')
        self.db = db
        self.order_id = order_id
        self.setWindowTitle('Редактировать заказ')
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        heading = QLabel(f'Редактировать заказ № {order_id}')
        heading.setObjectName('productName')
        layout.addWidget(heading)
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat('dd.MM.yyyy')
        self.client_combo = QComboBox()
        self.status_combo = QComboBox()
        for name, field in [('Дата', self.date_edit), ('Клиент', self.client_combo), ('Статус', self.status_combo)]:
            layout.addWidget(QLabel(name))
            layout.addWidget(field)
        self.load_order_data()
        self.changed = False
        self.date_button = QPushButton('Сохранить дату')
        self.date_button.clicked.connect(self.save_date)
        layout.insertWidget(3, self.date_button)
        self.items = parent.read_only_table(['Товар и вариант', 'Шт.', 'Сумма, ₽'])
        self.items.setSelectionBehavior(QTableWidget.SelectRows)
        self.items.setSelectionMode(QTableWidget.SingleSelection)
        self.items.setMaximumHeight(155)
        self.items.setMinimumWidth(505)
        for column in (1, 2):
            self.items.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        layout.addWidget(self.items)
        self.total = QLabel()
        self.total.setObjectName('price')
        layout.addWidget(self.total)
        self.remove_button = QPushButton('Удалить позицию')
        self.remove_button.clicked.connect(self.remove_item)
        layout.addWidget(self.remove_button)
        self.load_items()
        actions = QHBoxLayout()
        cancel = QPushButton('Закрыть')
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton('Сохранить')
        self.save_button.setObjectName('primary')
        self.save_button.clicked.connect(self.save_order)
        actions.addWidget(cancel)
        actions.addWidget(self.save_button)
        layout.addLayout(actions)

    def load_items(self):
        rows = self.db.get_order_items(self.order_id, include_ids=True)
        self.items.setRowCount(0)
        self.items.setRowCount(len(rows))
        for row, (name, variant, qty, price, total, key) in enumerate(rows):
            for col, value in enumerate((f'{name} · {variant}', str(qty), f'{qty * price:.2f}')):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, key)
                self.items.setItem(row, col, item)
        self.total.setText(f'Итого: {rows[0][4] if rows else 0:.2f} ₽')
        self.remove_button.setEnabled(bool(rows) and self.status_combo.currentData() != 'cancelled')

    def save_date(self):
        try:
            self.db.update_order_date(self.parent().user_id, self.order_id, self.date_edit.date().toPython())
        except ORDER_ERRORS:
            QMessageBox.warning(self, 'Заказы', 'Не удалось изменить дату.')
            return
        self.changed = True
        QMessageBox.information(self, 'Заказы', 'Дата обновлена')

    def remove_item(self):
        item = self.items.currentItem()
        if not item:
            QMessageBox.information(self, 'Заказы', 'Выберите позицию.')
            return
        name = self.items.item(item.row(), 0).text()
        if QMessageBox.question(self, 'Удалить позицию', f'Удалить «{name}» из заказа № {self.order_id}?',
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.db.remove_order_item(self.parent().user_id, self.order_id, item.data(Qt.UserRole))
            self.changed = True
        except ORDER_ERRORS:
            QMessageBox.warning(self, 'Заказы', 'Не удалось удалить позицию.')
            return
        try:
            self.load_items()
        except ORDER_ERRORS:
            QMessageBox.warning(self, 'Заказы', 'Позиция удалена. Откройте заказ заново для обновления списка.')
            self.accept()
            return
        QMessageBox.information(self, 'Заказы', 'Позиция удалена')

    def load_order_data(self):
        day, client, status = self.db.get_order(self.order_id)
        self.date_edit.setDate(day)
        self.client_combo.clear()
        for key, name in self.db.get_clients():
            self.client_combo.addItem(name, key)
        self.client_combo.setCurrentIndex(self.client_combo.findData(client))
        self.status_combo.clear()
        for code, label in STATUS_LABELS.items():
            if code == status or (code in ORDER_STATUSES and status != 'cancelled'):
                self.status_combo.addItem(label, code)
        self.status_combo.setCurrentIndex(self.status_combo.findData(status))

    def save_order(self):
        if self.parent().role_id != 1:
            return
        try:
            self.db.update_order(self.parent().user_id, self.order_id, self.date_edit.date().toPython(),
                                 self.client_combo.currentData(), self.status_combo.currentData())
        except ORDER_ERRORS:
            QMessageBox.warning(self, 'Заказы', 'Не удалось сохранить заказ. Проверьте клиента и права доступа.')
            return
        QMessageBox.information(self, 'Заказы', 'Заказ обновлён')
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self, db, role_id=None, *, user_id=None, full_name=None, role_name=None, category=None,
                 product_ids=(), highlight_price=False, stock_lesson=False):
        """Построить каталог для заданной роли и режима."""
        super().__init__()
        self.db = db
        self.user_id = user_id
        self.role_id = role_id
        self.full_name = full_name
        self.role_name = role_name or 'Гость'
        self.highlight_price = highlight_price
        self.stock_lesson = stock_lesson
        self.product_ids = set(product_ids)
        self.products = None
        self.login_window = None
        self.setWindowTitle('Мир рыбалки — Каталог')
        self.setWindowIcon(QIcon(str(RESOURCES / 'icon.ico')))
        self.resize(960, 680)
        self.setStyleSheet(STYLE)

        self.setup_ui(category)
        self.setup_role_interface()

    def setup_ui(self, category=None):
        """Собрать шапку, переключатели каталога и область карточек."""
        self.panel = QWidget()
        self.panel.setObjectName('catalog')
        outer = QVBoxLayout(self.panel)
        outer.setContentsMargins(22, 16, 22, 16)
        header_widget = QWidget()
        header_widget.setObjectName('catalog_header')
        header = QHBoxLayout(header_widget)
        logo = QLabel()
        logo.setObjectName('catalog_logo')
        logo.setPixmap(QPixmap(str(RESOURCES / 'logo.png')).scaledToWidth(174, Qt.TransformationMode.SmoothTransformation))
        header.addWidget(logo)
        header.addStretch()
        profile_icon = QLabel()
        profile_icon.setPixmap(self.style().standardIcon(QStyle.StandardPixmap.SP_DirHomeIcon).pixmap(20, 20))
        header.addWidget(profile_icon)
        self.profile_label = QLabel(f'{self.full_name} ({self.role_name})' if self.full_name else 'Гость')
        self.profile_label.setTextFormat(Qt.TextFormat.PlainText)
        self.profile_label.setWordWrap(True)
        self.profile_label.setMinimumWidth(min(440, self.profile_label.fontMetrics().horizontalAdvance(
            self.profile_label.text()) + 20))
        self.profile_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.profile_label.setObjectName('profile')
        self.profile_label.setStyleSheet('font-weight: bold; font-size: 14px;')
        header.addWidget(self.profile_label)
        self.switch_button = QPushButton('Сменить пользователя')
        self.switch_button.clicked.connect(self.switch_user)
        header.addWidget(self.switch_button)
        self.logout_button = QPushButton('Выход')
        self.logout_button.clicked.connect(self.logout)
        header.addWidget(self.logout_button)
        outer.addWidget(header_widget)

        navigation = QHBoxLayout()
        self.back_button = QPushButton('Назад')
        self.back_button.clicked.connect(self.go_back)
        navigation.addWidget(self.back_button)
        self.page_title = QLabel()
        self.page_title.setObjectName('heading')
        navigation.addWidget(self.page_title)
        navigation.addStretch()
        outer.addLayout(navigation)

        self.stacked_widget = QStackedWidget()
        self.catalog_page = QWidget()
        self.product_page = QWidget()
        self.orders_page = QWidget()
        for page in (self.catalog_page, self.product_page, self.orders_page):
            self.stacked_widget.addWidget(page)
        outer.addWidget(self.stacked_widget, 1)
        self.setup_pages()
        self.stacked_widget.currentChanged.connect(self.update_title)
        self.stacked_widget.setCurrentIndex(0)
        self.update_title(0)

        catalog = QVBoxLayout(self.catalog_page)
        catalog.setContentsMargins(0, 0, 0, 0)
        role_actions = QHBoxLayout()
        self.order_button = QPushButton('Корзина')
        self.setup_cart()
        self.order_button.setProperty('primary', True)
        self.order_button.clicked.connect(self.show_customer_action)
        self.orders_button = QPushButton('Заказы')
        self.manager_button = self.orders_button
        self.add_order_button = QPushButton('Добавить заказ')
        self.edit_order_button = QPushButton('Редактировать заказ')
        self.add_order_button.clicked.connect(self.open_add_order)
        self.edit_order_button.clicked.connect(self.show_orders)
        self.manager_button.clicked.connect(self.show_orders)
        self.admin_button = QPushButton('Админ-панель')
        self.admin_button.clicked.connect(self.show_admin)
        for button in (self.order_button, self.orders_button, self.add_order_button,
                       self.edit_order_button, self.admin_button):
            role_actions.addWidget(button)
        role_actions.addStretch()
        catalog.addLayout(role_actions)
        controls = QHBoxLayout()
        category_label = QLabel('&Категория')
        controls.addWidget(category_label)
        self.categories = QComboBox()
        category_label.setBuddy(self.categories)
        self.categories.setAccessibleName('Категория')
        self.categories.setToolTip('Выберите «Все категории», чтобы снять только фильтр категории.')
        self.categories.setMinimumContentsLength(len('Все категории'))
        self.categories.addItem('Все категории', None)
        for name in self.db.get_categories():
            self.categories.addItem(name, name)
        controls.addWidget(self.categories)
        self.manufacturers = QComboBox()
        self.manufacturers.addItem('Все производители', None)
        for name in self.db.get_manufacturers():
            self.manufacturers.addItem(name, name)
        controls.addWidget(self.manufacturers)
        controls.addWidget(QLabel('Сортировка'))
        self.sort = QComboBox()
        self.sort.setAccessibleName('Сортировка товаров')
        self.sort.addItem('По каталогу', 0)
        self.sort.addItem('По возрастанию', 1)
        self.sort.addItem('По убыванию', 2)
        self.sort.addItem('По наименованию', 3)
        self.sort.setToolTip('Сортировка по цене учитывает скидку')
        controls.addWidget(self.sort)
        self.count = QLabel()
        controls.addWidget(self.count)
        catalog.addLayout(controls)
        self.search_input = QLineEdit()
        self.search_input.setObjectName('search_input')
        self.search_input.setPlaceholderText('Поиск...')
        self.search_input.setAccessibleName('Поиск по названию или описанию')
        self.search_input.setClearButtonEnabled(True)
        catalog.addWidget(self.search_input)
        self.catalog_status = QLabel()
        self.catalog_status.setObjectName('catalog_status')
        self.catalog_status.setWordWrap(True)
        self.catalog_status.hide()
        catalog.addWidget(self.catalog_status)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        catalog.addWidget(self.scroll, 1)
        self.setCentralWidget(self.panel)

        if category:
            index = self.categories.findData(category)
            if index >= 0:
                self.categories.setCurrentIndex(index)
        self.categories.currentIndexChanged.connect(self.load_products)
        self.manufacturers.currentIndexChanged.connect(self.load_products)
        self.sort.currentIndexChanged.connect(self.load_products)
        self.search_input.textChanged.connect(self.load_products)
        self.load_products()

    def setup_role_interface(self):
        """Открыть доступ только к действиям текущей роли пользователя."""
        staff = self.role_id in (1, 2)
        admin = self.role_id == 1
        self.role_stack.setVisible(staff)
        self.orders_page.setEnabled(staff)
        if staff:
            self.role_stack.setCurrentWidget(self.admin_page if admin else self.manager_page)
        elif self.stacked_widget.currentWidget() is self.orders_page:
            self.switch_page(0)

        permissions = (
            (self.order_button, self.role_id == 3),
            (self.orders_button, staff),
            (self.all_orders, staff),
            (self.add_order_button, staff),
            (self.edit_order_button, admin),
            (self.admin_button, admin),
        )
        for button, allowed in permissions:
            if allowed:
                button.show()
            else:
                button.hide()
            button.setEnabled(allowed)

    def setup_cart(self):
        self.cart_dialog = QDialog(self)
        self.cart_dialog.setWindowTitle('Корзина')
        self.cart_dialog.resize(790, 360)
        layout = QVBoxLayout(self.cart_dialog)
        title = QLabel('Корзина')
        title.setObjectName('heading')
        layout.addWidget(title)
        self.cart_table = self.read_only_table(['Товар и вариант', 'Количество', 'Цена, ₽', 'Сумма, ₽', 'product_id'])
        self.cart_table.setColumnHidden(4, True)
        self.cart_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.cart_table.setSelectionMode(QTableWidget.SingleSelection)
        header = self.cart_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, 5):
            header.setSectionResizeMode(column, QHeaderView.Fixed)
            self.cart_table.setColumnWidth(column, 105)
        layout.addWidget(self.cart_table)
        self.total_label = QLabel()
        self.total_label.setObjectName('price')
        layout.addWidget(self.total_label, alignment=Qt.AlignRight)
        actions = QHBoxLayout()
        back = QPushButton('Вернуться в каталог')
        back.clicked.connect(self.cart_dialog.reject)
        self.remove_button = QPushButton('Удалить')
        self.remove_button.clicked.connect(self.remove_from_cart)
        actions.addWidget(back)
        actions.addStretch()
        self.change_quantity_spin = QSpinBox()
        self.change_quantity_spin.setSuffix(' шт.')
        self.change_quantity_spin.setAccessibleName('Новое количество')
        self.change_button = QPushButton('Изменить')
        self.change_button.clicked.connect(self.change_quantity)
        actions.addWidget(self.change_quantity_spin)
        actions.addWidget(self.change_button)
        actions.addWidget(self.remove_button)
        self.confirm_button = QPushButton('Подтвердить заказ')
        self.confirm_button.setProperty('primary', True)
        self.confirm_button.clicked.connect(self.confirm_order)
        actions.addWidget(self.confirm_button)
        self.cart_table.itemSelectionChanged.connect(self.sync_quantity)
        layout.addLayout(actions)
        self.update_total()

    def show_customer_action(self):
        if self.role_id == 3:
            self.cart_dialog.exec()

    def confirm_order(self):
        if self.role_id != 3 or not self.user_id:
            return
        table = self.cart_table
        if not table.rowCount():
            QMessageBox.warning(self.cart_dialog, 'Заказ', 'Корзина пуста')
            return
        lines = []
        for row in range(table.rowCount()):
            key = table.item(row, 4)
            variant = key.data(Qt.UserRole)
            lines.append(OrderLine(int(key.text()), variant['variant_id'], variant['stock_item_id'],
                                   int(table.item(row, 1).text()), Decimal(table.item(row, 2).text())))
        try:
            order_id = self.db.save_order(self.user_id, lines)
        except StockError as error:
            QMessageBox.critical(self.cart_dialog, 'Недостаточно товара', str(error))
            self.refresh_catalog()
            return
        except (DatabaseUnavailable, psycopg.Error, ValueError):
            QMessageBox.critical(self.cart_dialog, 'Ошибка', 'Заказ не сохранён. Корзина оставлена без изменений.')
            return
        table.setRowCount(0)
        self.update_total()
        self.cart_dialog.accept()
        self.refresh_catalog()
        QMessageBox.information(self, 'Заказ оформлен', f'Заказ № {order_id} оформлен. Позиций: {len(lines)}.')

    def add_to_cart(self, product_id, name, variant_name, variant, quantity):
        if self.role_id != 3 or quantity < 1:
            return False
        table = self.cart_table
        row = table.rowCount()
        price = variant['price']
        for index in range(row):
            stored = table.item(index, 4).data(Qt.UserRole)
            if stored['stock_item_id'] == variant['stock_item_id']:
                if stored['price'] != price:
                    QMessageBox.warning(self, 'Корзина', 'Цена изменилась. Удалите прежнюю позицию.')
                    return False
                row = index
                quantity += int(table.item(row, 1).text())
                break
        if quantity > variant['quantity']:
            QMessageBox.warning(self, 'Корзина', 'С учётом корзины превышен доступный остаток.')
            return False
        if row == table.rowCount():
            table.insertRow(row)
        values = (f'{name} · {variant_name}', str(quantity), f'{price:.2f}',
                  f'{quantity * price:.2f}', str(product_id))
        for column, value in enumerate(values):
            table.setItem(row, column, QTableWidgetItem(value))
        table.item(row, 4).setData(Qt.UserRole, variant)
        self.update_total()
        return True

    def sync_quantity(self):
        table = self.cart_table
        active = bool(table.selectedItems())
        for control in (self.change_button, self.change_quantity_spin, self.remove_button):
            control.setEnabled(active)
        if active:
            row = table.currentRow()
            variant = table.item(row, 4).data(Qt.UserRole)
            self.change_quantity_spin.setRange(1, variant['quantity'])
            self.change_quantity_spin.setValue(int(table.item(row, 1).text()))
        else:
            self.change_quantity_spin.setRange(0, 0)

    def change_quantity(self):
        table = self.cart_table
        if not table.selectedItems():
            return
        row = table.currentRow()
        quantity = self.change_quantity_spin.value()
        price = Decimal(table.item(row, 2).text())
        table.item(row, 1).setText(str(quantity))
        table.item(row, 3).setText(f'{quantity * price:.2f}')
        self.update_total()

    def remove_from_cart(self):
        row = self.cart_table.currentRow()
        if row >= 0 and self.cart_table.selectedItems():
            self.cart_table.removeRow(row)
            self.update_total()

    def update_total(self):
        table = self.cart_table
        count = table.rowCount()
        total = sum((Decimal(table.item(row, 3).text()) for row in range(count)), Decimal(0))
        self.total_label.setText(f'Итого: {total:.2f} ₽' if count else 'Итого: 0 ₽')
        self.sync_quantity()
        self.order_button.setText(f'Корзина ({count})' if count else 'Корзина')

    def order_product(self, product):
        """Показать покупателю остатки выбранной модели."""
        if self.role_id == 3 and product.quantity > 0:
            self.show_product(product)

    @staticmethod
    def read_only_table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().hide()
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setAlternatingRowColors(True)
        return table

    def setup_pages(self):
        details = QVBoxLayout(self.product_page)
        self.detail_area = QScrollArea()
        self.detail_area.setWidgetResizable(True)
        self.detail_area.setFixedHeight(172)
        self.detail_area.setWidget(QLabel('Выберите товар в каталоге.', alignment=ALIGN_CENTER))
        details.addWidget(self.detail_area)
        self.stock_table = self.read_only_table(['Вариант товара', 'Остаток, шт.'])
        details.addWidget(self.stock_table, 1)
        self.all_orders = QPushButton('Все заказы')
        self.all_orders.clicked.connect(self.show_orders)
        self.all_orders.setVisible(self.role_id in (1, 2))
        details.addWidget(self.all_orders)

        orders = QVBoxLayout(self.orders_page)
        self.role_stack = QStackedWidget()
        self.manager_page = QWidget()
        self.admin_page = QWidget()
        for page, title in ((self.manager_page, 'Менеджер'), (self.admin_page, 'Администратор')):
            line = QHBoxLayout(page)
            line.setContentsMargins(0, 0, 0, 0)
            label = QLabel(title)
            label.setObjectName('productName')
            line.addWidget(label)
            line.addStretch()
            if page is self.admin_page:
                self.edit_selected = QPushButton('Редактировать заказ')
                self.edit_selected.clicked.connect(self.open_edit_order)
                line.addWidget(self.edit_selected)
                self.delete_selected = QPushButton('Удалить заказ')
                self.delete_selected.clicked.connect(self.delete_order)
                line.addWidget(self.delete_selected)
                roles = QPushButton('Справочник ролей')
                roles.clicked.connect(self.show_admin)
                line.addWidget(roles)
            refresh = QPushButton('Обновить список')
            refresh.clicked.connect(self.show_orders)
            line.addWidget(refresh)
            self.role_stack.addWidget(page)
        self.role_stack.setMaximumHeight(self.role_stack.sizeHint().height() + 6)
        orders.addWidget(self.role_stack)
        self.orders_origin = 0
        self.orders_table = self.read_only_table(['Дата', 'ФИО клиента', 'Сумма', 'Статус'])
        self.orders_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.orders_table.setSelectionMode(QTableWidget.SingleSelection)
        self.orders_table.cellClicked.connect(self.on_order_click)
        self.orders_table.cellActivated.connect(self.on_order_click)
        orders.addWidget(self.orders_table, 3)
        self.details_title = QLabel('Выберите заказ, чтобы посмотреть состав.')
        orders.addWidget(self.details_title)
        self.details_table = self.read_only_table(['Товар и вариант', 'Количество', 'Цена, ₽', 'Сумма, ₽'])
        for column in range(1, 4):
            self.details_table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.details_table.hide()
        orders.addWidget(self.details_table, 1)
        self.order_total_label = QLabel()
        self.order_total_label.setObjectName('price')
        self.order_total_label.hide()
        orders.addWidget(self.order_total_label, alignment=Qt.AlignRight)

    def update_title(self, index):
        title = ('Каталог', 'Карточка товара', 'Заказы')[index]
        self.setWindowTitle(f'Мир рыбалки — {title}')
        self.page_title.setText(title)
        self.back_button.setEnabled(index > 0)

    def switch_page(self, index):
        if index == 2 and self.role_id not in (1, 2):
            return
        if 0 <= index < self.stacked_widget.count():
            self.stacked_widget.setCurrentIndex(index)
            if index == 0:
                self.refresh_catalog()

    def refresh_catalog(self):
        """Перечитать остатки, сохранив введённый запрос и фильтры."""
        self.load_products()

    def go_back(self):
        current_index = self.stacked_widget.currentIndex()
        if current_index == 2:
            self.switch_page(self.orders_origin)
        elif current_index == 1:
            self.switch_page(0)

    def open_product_card(self, product_id):
        card = ProductCard(product_id, self)
        card.exec()
        card.deleteLater()
        self.load_products()

    def show_product(self, product):
        try:
            rows = self.db.execute_query(
                'SELECT v.variant_name, s.available_quantity FROM public.stock_items s '
                'JOIN public.variants v USING (variant_id) WHERE s.product_id = %s ORDER BY v.variant_id',
                (product.product_id,),
            )
        except (DatabaseUnavailable, psycopg.Error):
            QMessageBox.warning(self, 'Карточка товара', 'Не удалось получить остатки.')
            return
        self.stock_table.clearSelection()
        self.stock_table.setRowCount(len(rows))
        for row, (name, quantity) in enumerate(rows):
            self.stock_table.setItem(row, 0, QTableWidgetItem(name))
            self.stock_table.setItem(row, 1, QTableWidgetItem(str(quantity)))
        card = create_card(
            product, highlight_price=self.highlight_price, stock_lesson=self.stock_lesson,
        )
        self.detail_area.setWidget(card)
        self.switch_page(1)

    def delete_order(self):
        if self.role_id != 1:
            return
        item = self.orders_table.currentItem()
        if not item or not item.data(Qt.UserRole):
            QMessageBox.information(self, 'Заказы', 'Выберите заказ в списке.')
            return
        order_id = item.data(Qt.UserRole)
        answer = QMessageBox.question(self, 'Удалить заказ',
                                      f'Вы уверены, что хотите удалить заказ № {order_id} и все его позиции?',
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            self.db.delete_order(self.user_id, order_id)
        except psycopg.errors.ForeignKeyViolation as error:
            deletion_warning(self, error, 'Заказ')
            return
        except ORDER_ERRORS:
            QMessageBox.warning(self, 'Заказы', 'Не удалось удалить заказ. Проверьте права и подключение.')
            return
        self.refresh_after_change(deleted_row=item.row())
        QMessageBox.information(self, 'Заказы', 'Заказ удалён')

    def open_edit_order(self):
        item = self.orders_table.currentItem()
        if self.role_id != 1:
            return
        if not item or not item.data(Qt.UserRole):
            QMessageBox.information(self, 'Заказы', 'Выберите заказ в списке.')
            return
        order_id = item.data(Qt.UserRole)
        try:
            form = EditOrderDialog(self.db, self, order_id)
        except ORDER_ERRORS:
            QMessageBox.warning(self, 'Заказы', 'Не удалось загрузить заказ.')
            return
        if form.exec() == QDialog.Accepted or form.changed:
            self.refresh_after_change(order_id)
        form.deleteLater()

    def open_add_order(self):
        if self.role_id not in (1, 2):
            return
        try:
            dialog = AddOrderDialog(self.db, self)
        except (DatabaseUnavailable, psycopg.Error):
            QMessageBox.warning(self, 'Заказы', 'Не удалось получить список клиентов.')
            return
        if dialog.exec() == QDialog.Accepted:
            items = AddOrderDialog(self.db, self, dialog.order_id)
            items.exec()
            items.deleteLater()
            self.refresh_after_change(dialog.order_id)
        dialog.deleteLater()

    def refresh_after_change(self, order_id=None, *, deleted_row=None):
        # После фиксации не оставляем на экране старые строки, даже если сеть недоступна.
        self.orders_table.setRowCount(0)
        self.details_table.setRowCount(0)
        self.order_total_label.hide()
        self.details_title.setText('Обновите список заказов.')
        self.show_orders(order_id, fallback_row=deleted_row)

    def show_orders(self, selected_id=None, *, fallback_row=None):
        # Сигнал clicked передаёт флаг checked, он не является номером заказа.
        if isinstance(selected_id, bool):
            selected_id = None
        if self.role_id not in (1, 2) or not self.load_orders(selected_id, fallback_row=fallback_row):
            return
        if self.stacked_widget.currentIndex() != 2:
            self.orders_origin = self.stacked_widget.currentIndex()
        self.switch_page(2)

    def load_orders(self, selected_id=None, *, fallback_row=None):
        if self.role_id not in (1, 2):
            return False
        try:
            rows = self.db.get_orders()
        except (DatabaseUnavailable, psycopg.Error):
            QMessageBox.warning(self, 'Заказы', 'Не удалось загрузить заказы.')
            return False
        if rows and fallback_row is not None:
            selected_id = rows[min(max(0, fallback_row), len(rows) - 1)][0]
        previous = self.orders_table.currentItem()
        if selected_id is None and previous:
            selected_id = previous.data(Qt.UserRole)
        self.order_total_label.hide()
        self.details_table.hide()
        self.details_table.setRowCount(0)
        self.details_title.setText('Выберите заказ, чтобы посмотреть состав.' if rows else 'Заказов пока нет.')
        self.orders_table.setRowCount(0)
        self.orders_table.setRowCount(len(rows))
        for row, (number, date, name, total, status) in enumerate(rows):
            values = (date.strftime('%d.%m.%Y'), name, f'{total:.2f} ₽', STATUS_LABELS.get(status, status or 'Не указан'))
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, number)
                item.setToolTip(f'Заказ № {number}')
                self.orders_table.setItem(row, col, item)
            if number == selected_id:
                self.orders_table.selectRow(row)
                self.orders_table.scrollToItem(self.orders_table.item(row, 0))
                self.load_order_details(number)
        return True

    def on_order_click(self, row, column):
        item = self.orders_table.item(row, column)
        if item is not None:
            self.load_order_details(item.data(Qt.UserRole))

    def load_order_details(self, order_id):
        if self.role_id not in (1, 2) or not order_id:
            return
        self.order_total_label.hide()
        self.details_table.hide()
        self.details_table.setRowCount(0)
        try:
            rows = self.db.get_order_items(order_id)
        except (DatabaseUnavailable, psycopg.Error):
            self.details_title.setText('Не удалось загрузить состав заказа.')
            return
        self.load_total(order_id, rows)
        if not rows:
            self.details_title.setText(f'Заказ № {order_id} не содержит позиций.')
            return
        self.details_title.setText(f'Состав заказа № {order_id}')
        self.details_table.setRowCount(len(rows))
        for row, (product, variant, qty, price, _) in enumerate(rows):
            values = (f'{product} · {variant}' if variant else product, str(qty),
                      f'{price:.2f}', f'{price * qty:.2f}')
            for col, value in enumerate(values):
                self.details_table.setItem(row, col, QTableWidgetItem(value))
        self.details_table.show()

    def load_total(self, order_id, rows=None):
        """Получить сумму из того же снимка данных, что и позиции."""
        if self.role_id not in (1, 2) or not order_id:
            return
        if rows is None:
            rows = self.db.get_order_items(order_id)
        total = rows[0][4] if rows else Decimal(0)
        self.order_total_label.setText(f'Итого: {total:.2f} ₽')
        self.order_total_label.show()
        current = self.orders_table.currentRow()
        if current >= 0 and self.orders_table.item(current, 0).data(Qt.UserRole) == order_id:
            self.orders_table.item(current, 2).setText(f'{total:.2f} ₽')

    def show_admin(self):
        """Показать результат проверки справочника ролей администратору."""
        if self.role_id == 1:
            count = self.db.execute_query('SELECT count(*) FROM public.roles')[0][0]
            QMessageBox.information(self, 'Админ-панель', f'Ролей в учебной базе: {count}.')

    def logout(self):
        reply = QMessageBox.warning(
            self, 'Предупреждение', 'Вы уверены, что хотите выйти?',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.close()

    def switch_user(self):
        from .login_window import LoginWindow
        self.login_window = LoginWindow(self.db, stock_lesson=self.stock_lesson)
        self.login_window.show()
        self.close()

    def load_products(self):
        """Перестроить каталог после любого изменения фильтров или поиска."""
        try:
            products = self.db.get_products(
                category=self.categories.currentData(), manufacturer=self.manufacturers.currentData(),
                search=self.search_input.text().strip(), sort=self.sort.currentData(),
            )
        except (DatabaseUnavailable, psycopg.Error) as error:
            if self.products is None:
                raise
            LOGGER.warning('Не удалось обновить каталог (%s).', type(error).__name__)
            self.catalog_status.setText('Каталог временно недоступен. Показаны предыдущие результаты.')
            self.catalog_status.show()
            return
        self.catalog_status.hide()
        self.products = [p for p in products if not self.product_ids or p.product_id in self.product_ids]
        content = QWidget()
        content.setObjectName('catalogContents')
        layout = QVBoxLayout(content)
        if not self.products:
            empty = QLabel('Ничего не найдено. Измените запрос или сбросьте фильтры.')
            empty.setObjectName('emptyResults')
            empty.setAlignment(ALIGN_CENTER)
            layout.addWidget(empty)
        for product in self.products:
            layout.addWidget(create_card(
                product, highlight_price=self.highlight_price, stock_lesson=self.stock_lesson,
                details_action=self.show_product, open_card=self.open_product_card,
                order=self.order_product if self.role_id == 3 else None,
            ))
        layout.addStretch()
        self.scroll.setWidget(content)
        self.count.setText(f'Товаров: {len(self.products)}')


class ConnectionWindow(QMainWindow):
    def __init__(self, db):
        """Показать статус подключения и число записей каталога."""
        super().__init__()
        self.db = db
        self.setWindowTitle('Мир рыбалки — PostgreSQL')
        self.setWindowIcon(QIcon(str(RESOURCES / 'icon.ico')))
        self.resize(680, 430)
        panel = QWidget()
        panel.setObjectName('overview')
        self.setStyleSheet(STYLE)
        body = QVBoxLayout(panel)
        body.addStretch()
        logo = QLabel(alignment=ALIGN_CENTER)
        logo.setPixmap(QPixmap(str(RESOURCES / 'logo.png')).scaledToWidth(350))
        body.addWidget(logo)
        heading = QLabel('Проверка соединения PostgreSQL', alignment=ALIGN_CENTER)
        heading.setObjectName('heading')
        body.addWidget(heading)
        count = db.execute_query('SELECT count(*) FROM public.products')[0][0]
        body.addWidget(QLabel(f'Пул 1–5 соединений · Получено моделей: {count}', alignment=ALIGN_CENTER))
        body.addStretch()
        self.setCentralWidget(panel)

    def closeEvent(self, event):
        """Освободить пул учебной демонстрации подключения."""
        self.db.close_all()
        event.accept()
