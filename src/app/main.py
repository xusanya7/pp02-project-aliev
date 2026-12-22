"""Run from the project directory with python -m src.app.main."""
import os
from pathlib import Path
import sys

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDateEdit, QDialog, QHeaderView, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QInputDialog,
)
from psycopg2 import Error

from .store import ConnectionFailure, Store

ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "assets"
QSS = """
QWidget { background: white; color: black; }
QLineEdit, QComboBox, QSpinBox, QDateEdit { padding: 6px; background: #D2F6E7; }
QPushButton { padding: 7px 12px; border: 1px solid #70B2AF; border-radius: 4px; }
QPushButton:hover, QPushButton[primary="true"] { background: #70B2AF; }
QPushButton:disabled { color: #696969; border-color: #bbbbbb; }
QHeaderView::section { background: #D2F6E7; padding: 6px; }
"""


def rub(amount):
    return f"{amount:.2f} ₽" if amount is not None else "—"


def button(text, fn, primary=False):
    widget = QPushButton(text)
    widget.setProperty("primary", primary)
    widget.clicked.connect(fn)
    return widget


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    widget.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return widget


def display(widget, rows):
    widget.setRowCount(len(rows))
    for y, row in enumerate(rows):
        for x, value in enumerate(row):
            widget.setItem(y, x, QTableWidgetItem(str(value)))


class Window(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.setWindowTitle("Мир рыбалки")
        self.setWindowIcon(QIcon(str(ASSETS / "Мир рыбалки.ico")))
        self.resize(1120, 710)
        self.show_login()

    def page(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(20, 16, 20, 16)
        self.setCentralWidget(panel)
        return layout

    def attempt(self, action):
        try:
            return action()
        except ConnectionFailure as error:
            QMessageBox.warning(self, "Подключение к PostgreSQL", str(error))
        except (ValueError, PermissionError) as error:
            QMessageBox.warning(self, "Мир рыбалки", str(error))
        except Error as error:
            message = "Проверьте подключение к локальной базе PostgreSQL." if not error.pgcode else "База отклонила операцию. Данные сохранены только после успешного завершения."
            QMessageBox.warning(self, "Ошибка базы данных", message)
        return None

    def show_login(self):
        self.user = None
        self.cart = {}
        self.cart_labels = {}
        self.items_in_catalog = []
        layout = self.page()
        layout.addStretch()
        logo = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        logo.setPixmap(QPixmap(str(ASSETS / "Мир рыбалки.png")).scaledToWidth(420, Qt.TransformationMode.SmoothTransformation))
        layout.addWidget(logo)
        heading = QLabel("Автоматизация продаж магазина «Мир рыбалки»",
                         alignment=Qt.AlignmentFlag.AlignCenter)
        heading.setFont(QFont("Calibri", 16, QFont.Weight.Bold))
        layout.addWidget(heading)
        self.login_field = QLineEdit()
        self.login_field.setPlaceholderText("Логин")
        self.login_field.setMaximumWidth(350)
        layout.addWidget(self.login_field, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.login_field.returnPressed.connect(self.sign_in)
        layout.addWidget(button("Войти", self.sign_in, True), alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(button("Пароль подключения PostgreSQL", self.set_database_password),
                         alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(button("Продолжить гостем", lambda: self.show_catalog(None)), alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(button("Выход", self.close), alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()
        layout.addWidget(QLabel("Версия 1.0", alignment=Qt.AlignmentFlag.AlignRight))

    def set_database_password(self):
        config = self.store.config
        password, accepted = QInputDialog.getText(
            self, "Подключение к PostgreSQL",
            f"{config['dbname']} · {config['host']}:{config['port']}\n"
            f"Пароль пользователя {config['user']}:",
            QLineEdit.EchoMode.Password,
        )
        if accepted and password:
            self.store.close()
            config["password"] = password
            if self.attempt(self.store.categories) is None:
                config.pop("password", None)
                self.store.close()
            else:
                QMessageBox.information(self, "Подключение к PostgreSQL",
                                        "Подключение установлено. Категории каталога доступны.")

    def sign_in(self):
        user = self.attempt(lambda: self.store.login(self.login_field.text()))
        if user:
            self.show_catalog(user)

    def show_catalog(self, user):
        categories = self.attempt(self.store.categories)
        if categories is None:
            return
        self.user = user
        layout = self.page()
        bar = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(QPixmap(str(ASSETS / "Мир рыбалки.png")).scaledToWidth(260, Qt.TransformationMode.SmoothTransformation))
        bar.addWidget(logo)
        bar.addStretch()
        bar.addWidget(QLabel(f"{user.name} · {user.role}" if user else "Гость"))
        if user:
            bar.addWidget(button("Корзина", self.show_cart))
            if user.staff:
                bar.addWidget(button("Заказы", self.show_orders))
        bar.addWidget(button("Выйти", self.show_login))
        layout.addLayout(bar)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по названию")
        self.category = QComboBox()
        self.category.addItem("Все категории", "")
        for row in categories:
            self.category.addItem(row["category_name"], row["category_name"])
        self.sort = QComboBox()
        self.sort.addItems(["По названию", "Сначала дешевле", "Сначала дороже"])
        for widget in [self.search, self.category, self.sort]:
            filters.addWidget(widget)
            widget.setVisible(bool(user))
        layout.addLayout(filters)
        self.catalog_table = table(["Модель", "Категория", "Производство", "Цена", "Остаток"])
        layout.addWidget(self.catalog_table, 4)
        details = QHBoxLayout()
        self.image = QLabel()
        self.image.setFixedSize(180, 130)
        details.addWidget(self.image)
        info = QVBoxLayout()
        self.description = QLabel()
        self.description.setWordWrap(True)
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        info.addWidget(self.description)
        self.variant = QComboBox()
        info.addWidget(self.variant)
        self.variant_price = QLabel()
        info.addWidget(self.variant_price)
        self.add = button("Добавить в корзину", self.add_item, True)
        info.addWidget(self.add)
        details.addLayout(info, 1)
        layout.addLayout(details)
        self.variant.currentIndexChanged.connect(self.show_variant)
        self.catalog_table.currentCellChanged.connect(self.show_product)
        self.search.textChanged.connect(self.refresh_catalog)
        self.category.currentIndexChanged.connect(self.refresh_catalog)
        self.sort.currentIndexChanged.connect(self.refresh_catalog)
        self.refresh_catalog()

    def refresh_catalog(self):
        products = self.attempt(lambda: self.store.catalog(
            self.user, self.search.text(), self.category.currentData(), self.sort.currentIndex()
        ))
        if products is None:
            return
        self.items_in_catalog = products
        self.catalog_table.blockSignals(True)
        display(self.catalog_table, [
            (r["product_name"], r["category_name"], r["manufacturer"], f'от {rub(r["base_price"])}', r["quantity"])
            for r in products
        ])
        for index, row in enumerate(products):
            if row["quantity"] <= 3:
                for col in range(self.catalog_table.columnCount()):
                    self.catalog_table.item(index, col).setBackground(QColor("#FF8080"))
        if products:
            self.catalog_table.setCurrentCell(0, 0)
        self.catalog_table.blockSignals(False)
        self.show_product()

    def show_product(self, *_):
        index = self.catalog_table.currentRow()
        self.variant.clear()
        if index < 0 or index >= len(self.items_in_catalog):
            self.description.setText("Товары не найдены")
            self.image.clear()
            self.show_variant()
            return
        product = self.items_in_catalog[index]
        image_name = Path(product["image_name"] or "").name
        pix = QPixmap(str(ASSETS / "Images" / image_name)) if image_name else QPixmap()
        if pix.isNull():
            pix = QPixmap(str(ASSETS / "picture.png"))
        self.image.setPixmap(pix.scaled(self.image.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation))
        self.description.setText(f'{product["description"]}\nСостав: {product["composition"]}')
        for r in self.attempt(lambda: self.store.stock(product["product_id"])) or []:
            self.variant.addItem(r["variant_name"], r)
        self.show_variant()

    def show_variant(self, *_):
        item = self.variant.currentData()
        self.add.setEnabled(bool(self.user and item and item["available_quantity"]))
        if item:
            quantity = item["available_quantity"]
            availability = f"{quantity} шт." if quantity else "Недоступно для заказа"
            self.variant_price.setText(f'{rub(item["current_price"])} · {availability}')
        else:
            self.variant_price.clear()

    def add_item(self):
        if not self.user:
            return
        item = self.variant.currentData()
        if not item:
            return
        key, price = item["stock_item_id"], item["current_price"]
        product = self.items_in_catalog[self.catalog_table.currentRow()]
        already, old_price = self.cart.get(key, (0, price))
        if already and old_price != price:
            QMessageBox.warning(self, "Корзина", "Цена изменилась. Удалите прежнюю позицию из корзины.")
            return
        limit = item["available_quantity"] - already
        if limit < 1:
            QMessageBox.warning(self, "Корзина", "В корзине уже находится весь доступный остаток.")
            return
        qty, ok = QInputDialog.getInt(self, "Количество", "Количество, шт.", 1, 1, limit)
        if ok:
            self.cart[key] = already + qty, price
            self.cart_labels[key] = f'{product["product_name"]} · {item["variant_name"]}'

    def show_cart(self):
        if not self.user:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Корзина")
        dialog.resize(660, 380)
        layout = QVBoxLayout(dialog)
        view = table(["Позиция", "Количество", "Цена", "Стоимость"])
        layout.addWidget(view)
        total = QLabel()
        layout.addWidget(total)
        client = QComboBox()
        client.addItem("Заказать для себя", None)
        if self.user.staff:
            for r in self.attempt(lambda: self.store.clients(self.user)) or []:
                client.addItem(r["name"], r["user_id"])
            layout.addWidget(client)

        def refresh():
            display(view, [(self.cart_labels[k], q, rub(p), rub(q * p)) for k, (q, p) in self.cart.items()])
            total.setText(f"Итого: {rub(sum(q * p for q, p in self.cart.values()))}")

        def selected():
            return list(self.cart)[view.currentRow()] if view.currentRow() >= 0 else None

        def edit():
            if (key := selected()) is None:
                return
            qty, price = self.cart[key]
            rows = self.attempt(lambda: self.store.read(
                "SELECT available_quantity FROM public.stock_items WHERE stock_item_id = %s", (key,)
            ))
            if rows is None:
                return
            limit = rows[0]["available_quantity"] if rows else 0
            if limit < 1:
                QMessageBox.warning(dialog, "Корзина", "Товара больше нет в наличии. Удалите позицию.")
                return
            new_qty, ok = QInputDialog.getInt(
                dialog, "Количество", "Количество, шт.", min(qty, limit), 1, limit
            )
            if ok:
                self.cart[key] = new_qty, price
                refresh()

        def remove():
            if (key := selected()) is not None:
                self.cart.pop(key)
                self.cart_labels.pop(key)
                refresh()

        def checkout():
            if QMessageBox.question(dialog, "Подтверждение", "Оформить заказ?") != QMessageBox.StandardButton.Yes:
                return
            order_id = self.attempt(lambda: self.store.checkout(self.user, self.cart, client.currentData()))
            if order_id is not None:
                self.cart.clear()
                self.cart_labels.clear()
                dialog.accept()
                self.refresh_catalog()
                QMessageBox.information(self, "Заказ оформлен", f"Номер заказа: {order_id}")

        actions = QHBoxLayout()
        for label, handler in [("Изменить количество", edit), ("Удалить позицию", remove), ("Оформить", checkout)]:
            actions.addWidget(button(label, handler, handler == checkout))
        layout.addLayout(actions)
        refresh()
        dialog.exec()

    def show_orders(self):
        if not self.user or not self.user.staff:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Заказы")
        dialog.resize(790, 620)
        layout = QVBoxLayout(dialog)
        orders = table(["Номер", "Дата", "Клиент", "Итого"])
        details = table(["Модель", "Производство", "Вариант", "Шт.", "Цена продажи", "Сумма"])
        layout.addWidget(orders)
        layout.addWidget(details)
        order_rows, item_rows = [], []
        date = QDateEdit()
        date.setCalendarPopup(True)
        date.setDisplayFormat("dd.MM.yyyy")

        def selected_order():
            return order_rows[orders.currentRow()] if 0 <= orders.currentRow() < len(order_rows) else None

        def update_items(*_):
            order = selected_order()
            item_rows[:] = self.attempt(lambda: self.store.items(self.user, order["order_id"])) or [] if order else []
            display(details, [
                (r["product_name"], r["manufacturer"], r["variant_name"], r["quantity"], rub(r["unit_price"]), rub(r["total"]))
                for r in item_rows
            ])
            if order:
                dt = order["order_date"]
                date.setDate(QDate(dt.year, dt.month, dt.day))

        def refresh():
            order_rows[:] = self.attempt(lambda: self.store.orders(self.user)) or []
            display(orders, [(r["order_id"], r["order_date"].strftime("%d.%m.%Y"), r["client"], rub(r["total"])) for r in order_rows])
            if order_rows:
                orders.setCurrentCell(0, 0)
            update_items()
            self.refresh_catalog()

        def delete(line=False):
            order = selected_order()
            index = details.currentRow()
            if not order or (line and not 0 <= index < len(item_rows)):
                return
            last = line and len(item_rows) == 1
            prompt = "Это последняя строка. Удалить весь заказ?" if last else "Удалить строку заказа?" if line else "Удалить заказ?"
            if QMessageBox.question(dialog, "Подтверждение", prompt) == QMessageBox.StandardButton.Yes:
                key = item_rows[index]["order_item_id"] if line else None
                self.attempt(lambda: self.store.delete(self.user, order["order_id"], key, last))
                refresh()

        def change_date():
            if order := selected_order():
                self.attempt(lambda: self.store.change_date(self.user, order["order_id"], date.date().toPython()))
                refresh()

        actions = QHBoxLayout()
        actions.addWidget(button("Удалить заказ", delete))
        if self.user.role == "Администратор":
            actions.addWidget(button("Удалить строку", lambda: delete(True)))
            actions.addWidget(date)
            actions.addWidget(button("Сохранить дату", change_date))
        layout.addLayout(actions)
        orders.currentCellChanged.connect(update_items)
        refresh()
        dialog.exec()


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("Calibri", 11))
    app.setStyleSheet(QSS)
    store = Store(host=os.getenv("PGHOST", "127.0.0.1"),
                  port=os.getenv("PGPORT", "5432"),
                  dbname=os.getenv("PGDATABASE", "mir_rybalki"),
                  user=os.getenv("PGUSER", "postgres"))
    app.aboutToQuit.connect(store.close)
    window = Window(store)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
