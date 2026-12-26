"""Вход в локальную учебную базу варианта 15."""
import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton

from src.database import Database, UserProfile
from src.login_window import LoginWindow, validate_login


@pytest.fixture
def dialog(monkeypatch):
    app = QApplication.instance() or QApplication([])
    db = Database()
    form = LoginWindow(db)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: pytest.fail(args[-1]))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: QMessageBox.Ok)
    form.show()
    yield form
    if form.main_window is not None:
        form.main_window.close()
    form.reject()
    app.processEvents()
    db.close_all()


def button(dialog, caption):
    return next(b for b in dialog.findChildren(QPushButton) if b.text() == caption)


@pytest.mark.parametrize("action", ["escape", "cancel"])
def test_cancel(dialog, action):
    if action == "escape":
        QTest.keyClick(dialog, Qt.Key_Escape)
    else:
        button(dialog, "Отмена").click()
    assert dialog.result() == QDialog.Rejected
    assert not dialog.isVisible() and dialog.main_window is None


requires_db = pytest.mark.skipif(
    os.getenv("PP02_TEST_DB") != "1", reason="Нужна учебная база варианта 15"
)


@requires_db
@pytest.mark.parametrize("login, role", [(1, 1), (2, 2), (4, 3)])
def test_profile(dialog, login, role):
    dialog.login_input.setText(f" test_user_{login:02} ")
    dialog.login_button.click()
    assert dialog.result() == QDialog.Accepted
    assert dialog.main_window.isVisible()
    label = dialog.main_window.profile_label
    assert label.text() == f"Тестовый Пользователь {login} ({dialog.main_window.role_name})"
    assert label.font().bold() and label.alignment() & Qt.AlignRight
    assert (dialog.main_window.user_id, dialog.main_window.role_id) == (login, role)


@requires_db
@pytest.mark.parametrize("login, message", [
    ("unknown_user", "Пользователь не найден"),
])
def test_login_error(dialog, monkeypatch, login, message):
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: errors.append(text))
    dialog.login_input.setText(login)
    QTest.keyClick(dialog.login_input, Qt.Key_Return)
    assert errors == [message]
    assert dialog.isVisible() and dialog.main_window is None


@requires_db
def test_guest(dialog):
    button(dialog, "Гость").click()
    assert dialog.main_window.isVisible()
    assert dialog.main_window.user_id is None and dialog.main_window.role_id is None


@pytest.mark.parametrize("middle, expected", [
    (None, "Пример Анна"), ("  ", "Пример Анна"), (" Игоревна ", "Пример Анна Игоревна"),
])
def test_full_name(middle, expected):
    profile = UserProfile(1, 3, " Пример ", "Анна", middle, "Клиент")
    assert profile.full_name == expected

@requires_db
def test_page_sequence(dialog, monkeypatch):
    dialog.login_input.setText("test_user_02")
    dialog.login_button.click()
    window = dialog.main_window
    stack = window.stacked_widget
    assert stack.count() == 3 and stack.currentIndex() == 0
    window.go_back()
    assert stack.currentIndex() == 0 and not window.back_button.isEnabled()
    window.search_input.setText("Берег")
    window.scroll.widget().findChild(QPushButton, "details").click()
    assert stack.currentIndex() == 1 and window.windowTitle().endswith("Карточка товара")
    table = window.stock_table
    assert sum(int(table.item(i, 1).text()) for i in range(table.rowCount())) == window.products[0].quantity
    window.all_orders.click()
    assert stack.currentIndex() == 2 and window.windowTitle().endswith("Заказы")
    assert window.orders_table.rowCount() == window.db.execute_query("SELECT count(*) FROM orders")[0][0]
    window.back_button.click()
    assert stack.currentIndex() == 1 and window.page_title.text() == "Карточка товара"
    from unittest.mock import Mock
    reload_products = Mock(wraps=window.db.get_products)
    monkeypatch.setattr(window.db, "get_products", reload_products)
    window.back_button.click()
    reload_products.assert_called_once()
    assert reload_products.call_args.kwargs["search"] == "Берег"
    assert stack.currentIndex() == 0 and window.windowTitle().endswith("Каталог")
    assert window.search_input.text() == "Берег"


@requires_db
def test_guest_navigation(dialog):
    button(dialog, "Гость").click()
    window = dialog.main_window
    window.show_product(window.products[0])
    assert not window.all_orders.isVisible()
    window.show_orders()
    window.switch_page(2)
    assert window.stacked_widget.currentIndex() == 1


@requires_db
def test_greeting_before_accept(dialog, monkeypatch):
    notices = []

    def record(parent, title, text):
        notices.append((parent.isVisible(), title, text))

    monkeypatch.setattr(QMessageBox, "information", record)
    dialog.login_input.setText("test_user_04")
    dialog.login_button.click()
    assert notices == [(True, "Информация", "Добро пожаловать, Тестовый Пользователь 4!")]
    assert not dialog.isVisible()


@requires_db
@pytest.mark.parametrize("reply", [QMessageBox.Yes, QMessageBox.No])
def test_exit_confirmation(dialog, monkeypatch, reply):
    button(dialog, "Гость").click()
    window = dialog.main_window

    def confirm(parent, title, text, buttons, default):
        assert title == "Предупреждение" and text == "Вы уверены, что хотите выйти?"
        assert buttons == QMessageBox.Yes | QMessageBox.No and default == QMessageBox.No
        return reply

    monkeypatch.setattr(QMessageBox, "warning", confirm)
    window.logout_button.click()
    assert window.isVisible() == (reply == QMessageBox.No)
    assert window.login_window is None


@requires_db
def test_switch_user(dialog):
    button(dialog, "Гость").click()
    window = dialog.main_window
    window.switch_button.click()
    assert not window.isVisible() and window.login_window.isVisible()
    window.login_window.reject()


@pytest.mark.parametrize("raw", ["", "   ", "ab", " a "])
def test_invalid_input_before_lookup(dialog, monkeypatch, raw):
    monkeypatch.setattr(dialog.db, "find_profile", lambda login: pytest.fail("Запрос к БД"))
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: errors.append(text))
    dialog.login_input.setText(raw)
    dialog.login_button.click()
    assert errors == ["Логин должен содержать минимум 3 символа" if raw.strip()
                      else "Введите логин (пробелы не считаются)" if raw else "Введите логин"]
    assert dialog.isVisible() and dialog.main_window is None


def test_minimum_login():
    assert validate_login(" A Б ") == ("A Б", None)


@requires_db
def test_retry_login(dialog, monkeypatch):
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: errors.append(text))
    for raw in ("ab", "xyz123", " test_user_04 "):
        dialog.login_input.setText(raw)
        dialog.login_button.click()
    assert errors == ["Логин должен содержать минимум 3 символа", "Пользователь не найден"]
    assert dialog.main_window.user_id == 4


@requires_db
def test_customer_stock_navigation(dialog, monkeypatch):
    dialog.login_input.setText("test_user_04")
    dialog.login_button.click()
    window = dialog.main_window
    from PySide6.QtCore import QTimer
    QTimer.singleShot(100, window.cart_dialog.reject)
    window.order_button.click()
    assert window.total_label.text() == 'Итого: 0 ₽'
    actions = window.scroll.widget().findChildren(QPushButton, "productOrder")
    index = next(i for i, action in enumerate(actions) if action.isEnabled())
    assert actions[index].text() == "Остатки"
    actions[index].click()
    assert window.stacked_widget.currentIndex() == 1
    table = window.stock_table
    assert sum(int(table.item(i, 1).text()) for i in range(table.rowCount())) == window.products[index].quantity
    assert not window.detail_area.widget().findChild(QPushButton, "productOrder")


@requires_db
def test_product_card_modal(dialog, monkeypatch):
    from PySide6.QtCore import QTimer
    from src.main_window import ProductCard

    dialog.login_input.setText("test_user_04")
    dialog.login_button.click()
    window = dialog.main_window
    window.categories.setCurrentText("Удилища")
    window.sort.setCurrentIndex(2)
    products = list(window.products)
    messages = []
    opened = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[-1]))

    def inspect():
        card = QApplication.activeModalWidget()
        try:
            if isinstance(card, ProductCard):
                opened.append((card.product_id, card.name_label.text(), card.db is window.db,
                               card.variant_combo is card.size_combo, card.variant_combo.count(),
                               card.image_label.pixmap().isNull()))
                card.add_button.click()
        finally:
            if card is not None:
                card.reject()

    for index in (0, 1):
        product = products[index]
        QTimer.singleShot(100, inspect)
        window.scroll.widget().findChildren(QPushButton, "openCard")[index].click()
        assert opened[index] == (product.product_id, product.name, True, True, 3, False)
        assert window.products == products
    assert not messages
    assert window.cart_table.rowCount() == 2
    assert window.cart_table.isColumnHidden(4)
    for row in range(2):
        assert int(window.cart_table.item(row, 4).text()) == products[row].product_id


@requires_db
def test_card_stock_limits(dialog):
    from src.main_window import ProductCard

    card = ProductCard(1, dialog)
    assert card.name_label.text() == 'Спиннинг Берег'
    card.quantity_spin.setValue(1000)
    assert card.quantity_spin.value() == 23
    card.variant_combo.setCurrentIndex(2)
    assert card.quantity_spin.value() == card.quantity_spin.maximum() == 9
    assert card.variant_combo.currentData()['variant_id'] == 3
    card.show_photo(None)
    assert card.image_label.property('fallback') and not card.image_label.pixmap().isNull()
    for pid in (31, -1):
        empty = ProductCard(pid, dialog)
        assert not empty.add_button.isEnabled() and empty.quantity_spin.maximum() == 0


@requires_db
def test_upload_failures_keep_original(dialog, monkeypatch, tmp_path):
    import psycopg
    from src import main_window as ui

    dialog.role_id = 1
    card = ui.ProductCard(1, dialog)
    original = card.product['image_name']
    old = tmp_path / 'old.png'
    old.write_bytes((ui.RESOURCES / 'Images' / original).read_bytes())
    invalid = tmp_path / 'invalid.png'
    invalid.write_bytes(b'broken')
    before = card.image_label.pixmap().cacheKey()
    errors = []
    monkeypatch.setattr(ui, 'image_folder', lambda: tmp_path)
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: errors.append('db'))
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: errors.append('file'))

    def fail(*args):
        raise psycopg.Error('Сбой БД')

    monkeypatch.setattr(dialog.db, 'execute_update', fail)
    for name in ('', str(invalid), str(old)):
        monkeypatch.setattr(ui.QFileDialog, 'getOpenFileName', lambda *args: (name, ''))
        card.load_image()
        assert card.image_label.pixmap().cacheKey() == before
        assert card.product['image_name'] == original
        assert set(tmp_path.iterdir()) == {old, invalid}
    assert errors == ['file', 'db']
    dialog.role_id = 3
    card.load_image()
    assert errors == ['file', 'db']


@requires_db
def test_cart_variants_and_reset(dialog, monkeypatch):
    from src.main_window import ProductCard

    dialog.login_input.setText('test_user_04')
    dialog.login_button.click()
    window = dialog.main_window
    table = window.cart_table
    errors = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: errors.append(args[-1]))
    for index, qty in [(0, 1), (0, 2), (1, 1), (0, 23)]:
        card = ProductCard(1, window)
        card.variant_combo.setCurrentIndex(index)
        card.quantity_spin.setValue(qty)
        card.add_button.click()
    assert len(errors) == 1 and 'остаток' in errors[0]
    assert table.rowCount() == 2 and table.columnCount() == 5
    assert table.item(0, 1).text() == '3'
    assert table.item(1, 4).data(Qt.UserRole)['variant_id'] == 2
    assert window.total_label.text() == 'Итого: 6343.13 ₽'
    table.selectRow(0)
    window.remove_button.click()
    assert window.total_label.text() == 'Итого: 1865.63 ₽'
    table.selectRow(0)
    window.remove_button.click()
    assert window.total_label.text() == 'Итого: 0 ₽'
    assert not window.remove_button.isEnabled()


@requires_db
def test_edit_cart_quantity(dialog):
    from src.main_window import ProductCard

    dialog.login_input.setText('test_user_04')
    dialog.login_button.click()
    window = dialog.main_window
    table = window.cart_table
    card = ProductCard(1, window)
    card.add_button.click()
    table.clearSelection()
    window.change_quantity()
    assert not window.change_button.isEnabled()
    table.selectRow(0)
    window.change_quantity_spin.setValue(100)
    assert window.change_quantity_spin.value() == 23
    window.change_quantity_spin.setValue(3)
    window.change_button.click()
    assert table.item(0, 1).text() == '3'
    assert table.item(0, 3).text() == '4477.50'
    assert table.item(0, 4).text() == '1'
    assert window.total_label.text() == 'Итого: 4477.50 ₽'
    window.remove_button.click()
    assert not window.change_button.isEnabled()
    assert window.total_label.text() == 'Итого: 0 ₽'


@requires_db
def test_confirm_cart(dialog, monkeypatch):
    from src.main_window import ProductCard
    from decimal import Decimal
    from src.database import OrderLine, DatabaseUnavailable

    dialog.login_input.setText('test_user_04')
    dialog.login_button.click()
    window = dialog.main_window
    notices = []
    for kind in ('warning', 'critical', 'information'):
        monkeypatch.setattr(QMessageBox, kind, lambda *args: notices.append(args[-1]))
    window.confirm_button.click()
    assert notices == ['Корзина пуста']
    card = ProductCard(1, window)
    card.quantity_spin.setValue(2)
    card.add_button.click()

    def fail(*args):
        raise DatabaseUnavailable()

    monkeypatch.setattr(dialog.db, 'save_order', fail)
    window.confirm_button.click()
    assert window.cart_table.rowCount() == 1 and 'не сохранён' in notices[-1]

    def save(user_id, lines):
        assert user_id == 4
        assert lines == [OrderLine(1, 1, 1, 2, Decimal('1492.50'))]
        return 42

    monkeypatch.setattr(dialog.db, 'save_order', save)
    window.confirm_button.click()
    assert '42' in notices[-1] and window.cart_table.rowCount() == 0
    assert window.total_label.text() == 'Итого: 0 ₽'


@requires_db
def test_stock_rollback(dialog):
    from src.database import OrderLine, StockError
    from decimal import Decimal

    db = dialog.db
    sql = 'SELECT available_quantity FROM stock_items WHERE stock_item_id = 1'
    before = db.execute_query(sql)[0][0]
    with pytest.raises(StockError, match='Недостаточно'):
        with db.cursor() as cursor:
            db.decrease_stock(cursor, OrderLine(1, 1, 1, 2, Decimal('1492.50')))
            cursor.execute(sql)
            assert cursor.fetchone()[0] == before - 2
            db.decrease_stock(cursor, OrderLine(9, 4, 25, 1000000, Decimal('142.50')))
    assert db.execute_query(sql)[0][0] == before


@requires_db
def test_stock_variant_mismatch(dialog):
    from src.database import OrderLine, StockError
    from decimal import Decimal

    with pytest.raises(StockError, match='Нет остатков'):
        with dialog.db.cursor() as cursor:
            dialog.db.decrease_stock(cursor, OrderLine(1, 2, 1, 1, Decimal('1492.50')))


def test_update_must_affect_one_row():
    from unittest.mock import Mock
    from decimal import Decimal
    from src.database import OrderLine, StockError

    cursor = Mock(rowcount=0)
    cursor.fetchone.return_value = (10,)
    with pytest.raises(StockError, match='обновить остаток'):
        Database.decrease_stock(cursor, OrderLine(1, 1, 1, 2, Decimal('1492.50')))


@requires_db
def test_delete_protection(dialog, monkeypatch):
    from src.main_window import ProductCard
    from unittest.mock import Mock

    dialog.role_id = 3
    card = ProductCard(1, dialog)
    confirm = Mock(return_value=QMessageBox.No)
    delete = Mock(return_value=True)
    monkeypatch.setattr(QMessageBox, 'question', confirm)
    monkeypatch.setattr(dialog.db, 'delete_product', delete)
    card.delete_product()
    assert card.delete_button.isHidden() and not confirm.called
    dialog.role_id = 1
    card = ProductCard(1, dialog)
    card.delete_button.click()
    assert not delete.called and confirm.call_args.args[-1] == QMessageBox.No
    confirm.return_value = QMessageBox.Yes
    card.delete_button.click()
    delete.assert_called_once_with(1)
    assert card.result() == QDialog.Accepted


@requires_db
def test_delete_rollback(dialog):
    import psycopg

    db = dialog.db
    with db.cursor() as cursor:
        cursor.execute('SELECT product_id FROM stock_items JOIN order_items USING (stock_item_id) LIMIT 1')
        pid = cursor.fetchone()[0]
    before = db.get_product_details(pid)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.delete_product(pid)
    assert db.get_product_details(pid) == before
    assert not db.delete_product(-1)


@requires_db
def test_close_login_opens_read_only_guest(dialog):
    from src.main_window import ProductCard

    dialog.close()
    guest = dialog.main_window
    assert guest.isVisible() and guest.user_id is None and not dialog.isVisible()
    assert not guest.order_button.isVisible()
    card = ProductCard(1, guest)
    card.show()
    assert not card.add_button.isVisible() and not card.delete_button.isVisible()
    card.add_selected_to_cart()
    guest.confirm_order()
    assert guest.cart_table.rowCount() == 0
    card.close()


@requires_db
def test_identity_after_cart_edit_and_removal(dialog):
    from src.main_window import ProductCard

    dialog.login_input.setText('test_user_04')
    dialog.login_button.click()
    window = dialog.main_window
    table = window.cart_table
    for pid in (1, 9):
        card = ProductCard(pid, window)
        card.add_button.click()
    assert table.isColumnHidden(4)
    table.selectRow(1)
    window.change_quantity_spin.setValue(2)
    window.change_button.click()
    assert table.item(1, 4).text() == '9'
    table.selectRow(0)
    window.remove_button.click()
    assert table.item(0, 4).text() == '9'
    assert table.item(0, 4).data(Qt.UserRole)['stock_item_id'] == 25
    assert table.item(0, 1).text() == '2'


@requires_db
@pytest.mark.parametrize('login,index', [('test_user_01', 1), ('test_user_02', 0),
                                         ('test_user_04', None), (None, None)])
def test_nested_roles(dialog, login, index):
    if login:
        dialog.login_input.setText(login)
        dialog.login_button.click()
    else:
        dialog.open_guest()
    window = dialog.main_window
    stack = window.role_stack
    assert stack.parentWidget() is window.orders_page and stack.count() == 2
    window.show_orders()
    if index is None:
        assert window.stacked_widget.currentIndex() == 0
        assert stack.isHidden() and not window.manager_button.isVisible()
        return
    assert stack.currentIndex() == index and stack.isVisible()
    assert window.admin_page.isVisible() == (index == 1)
    assert window.manager_page.isVisible() == (index == 0)
    window.show_orders()
    window.back_button.click()
    assert window.stacked_widget.currentIndex() == 0


@requires_db
@pytest.mark.parametrize('login,expected', [
    ('test_user_01', (True, True, True)),
    ('test_user_02', (True, True, False)),
    ('test_user_04', (False, False, False)),
    (None, (False, False, False)),
])
def test_orders_button_visibility(dialog, login, expected):
    if login:
        dialog.login_input.setText(login)
        dialog.login_button.click()
    else:
        dialog.open_guest()
    window = dialog.main_window
    buttons = (window.orders_button, window.add_order_button, window.edit_order_button)
    assert tuple(b.isVisible() for b in buttons) == expected
    assert window.order_button.isVisible() == (login == 'test_user_04')
    window.role_id = None
    window.setup_role_interface()
    assert all(b.isHidden() and not b.isEnabled() for b in buttons)
    assert not window.admin_button.isVisible()
    assert not window.all_orders.isEnabled()


@requires_db
def test_order_list_and_click(dialog, monkeypatch):
    from decimal import Decimal

    dialog.login_input.setText('test_user_02')
    dialog.login_button.click()
    window = dialog.main_window
    window.orders_button.click()
    table = window.orders_table
    assert table.columnCount() == 4 and table.rowCount() > 0
    from PySide6.QtWidgets import QTableWidget
    assert table.selectionBehavior() == QTableWidget.SelectRows
    order_id = table.item(0, 0).data(Qt.UserRole)
    assert order_id == table.item(0, 3).data(Qt.UserRole)
    table.cellClicked.emit(0, 3)
    assert window.details_title.text() == f'Состав заказа № {order_id}'
    expected = window.db.execute_query(
        'SELECT SUM(quantity * unit_price) FROM order_items WHERE order_id = %s', (order_id,)
    )[0][0]
    assert table.item(0, 2).text() == f'{expected:.2f} ₽'
    details = window.details_table
    assert sum(Decimal(details.item(i, 3).text()) for i in range(details.rowCount())) == expected
    monkeypatch.setattr(window.db, 'get_orders', lambda: [])
    window.load_orders()
    assert table.rowCount() == details.rowCount() == 0
    assert window.details_table.isHidden()


@requires_db
def test_guest_cannot_read_orders(dialog, monkeypatch):
    dialog.open_guest()
    window = dialog.main_window
    monkeypatch.setattr(window.db, 'execute_query', lambda *args: pytest.fail('Доступ к заказам'))
    assert not window.load_orders()
    window.load_order_details(1)
    assert not window.details_table.isVisible()


@requires_db
def test_refresh_order_details(dialog, monkeypatch):
    from decimal import Decimal

    dialog.login_input.setText('test_user_02')
    dialog.login_button.click()
    window = dialog.main_window
    window.show_orders()
    table = window.orders_table
    table.selectRow(0)
    order_id = table.item(0, 0).data(Qt.UserRole)
    window.on_order_click(0, 0)
    assert window.order_total_label.text() == 'Итого: ' + table.item(0, 2).text()
    original = window.total_label.text()
    monkeypatch.setattr(window.db, 'get_order_items', lambda pid: [
        ('Леска', '0,18 мм', 2, Decimal('142.50'), Decimal('285.00'))
    ])
    window.load_orders()
    assert table.currentItem().data(Qt.UserRole) == order_id
    assert window.order_total_label.text() == 'Итого: 285.00 ₽'
    assert window.total_label.text() == original
    monkeypatch.setattr(window.db, 'get_order_items', lambda pid: [])
    window.load_order_details(order_id)
    assert window.order_total_label.text() == 'Итого: 0.00 ₽'
    assert window.details_table.isHidden()
    monkeypatch.setattr(window.db, 'get_order_items', lambda pid: pytest.fail('Пустой ID'))
    window.load_order_details(None)
    window.load_total(None)


@requires_db
def test_staff_order_dialog(dialog, monkeypatch):
    from src.main_window import AddOrderDialog
    from unittest.mock import Mock

    dialog.login_input.setText('test_user_02')
    dialog.login_button.click()
    window = dialog.main_window
    create = Mock(return_value=701)
    monkeypatch.setattr(window.db, 'create_order', create)
    form = AddOrderDialog(window.db, window)
    assert not form.save_button.isEnabled() and form.status_combo.currentText() == 'Новый'
    assert form.client_combo.findData(window.user_id) == -1
    form.cancel_button.click()
    create.assert_not_called()
    form = AddOrderDialog(window.db, window)
    form.client_combo.setCurrentIndex(form.client_combo.findData(4))
    form.status_combo.setCurrentIndex(1)
    form.save_button.click()
    create.assert_called_once_with(4, 'confirmed')
    assert form.order_id == 701 and form.result() == QDialog.Accepted


@requires_db
def test_reject_invalid_customer(dialog):
    with pytest.raises(ValueError, match='Клиент'):
        dialog.db.create_order(-1, 'new')
    with pytest.raises(ValueError, match='статус'):
        dialog.db.create_order(4, 'invalid')
    assert dialog.db.get_clients()


@requires_db
def test_staff_item_search_and_limits(dialog, monkeypatch):
    from src.main_window import AddOrderDialog
    from unittest.mock import Mock

    dialog.login_input.setText('test_user_02')
    dialog.login_button.click()
    window = dialog.main_window
    form = AddOrderDialog(window.db, window, 701)
    form.search_input.setText('бЕрЕг')
    form.product_combo.setCurrentIndex(form.product_combo.findData(1))
    assert form.size_combo.count() == 3
    form.size_combo.setCurrentIndex(2)
    form.quantity_spin.setValue(100)
    assert form.quantity_spin.value() == 9
    add = Mock()
    monkeypatch.setattr(window.db, 'add_order_item', add)
    form.add_button.click()
    oid, line = add.call_args.args
    assert (oid, line.product_id, line.variant_id, line.quantity) == (701, 1, 3, 9)
    form.search_input.setText('xyz-no-match')
    assert not form.add_button.isEnabled() and form.size_combo.count() == 0
    assert form.quantity_spin.maximum() == 0
    form.search_input.clear()
    form.product_combo.setCurrentIndex(form.product_combo.findData(31))
    assert not form.add_button.isEnabled()
    form.add_button.click()
    add.assert_called_once()


@requires_db
def test_order_item_rollback(dialog):
    import psycopg
    from src.database import OrderLine
    from decimal import Decimal

    db = dialog.db
    sql = 'SELECT available_quantity FROM stock_items WHERE stock_item_id = 1'
    before = db.execute_query(sql)
    oid = db.execute_query("SELECT MIN(order_id) FROM orders WHERE status <> 'cancelled'")[0][0]
    with pytest.raises(psycopg.errors.CheckViolation):
        db.add_order_item(oid, OrderLine(1, 1, 1, 1, Decimal('-1')))
    assert db.execute_query(sql) == before


@requires_db
@pytest.mark.parametrize('code,label', [('new', 'Новый'), ('confirmed', 'В обработке'), ('completed', 'Завершён')])
def test_order_status_roundtrip(dialog, code, label):
    from src.main_window import AddOrderDialog

    dialog.login_input.setText('test_user_02')
    dialog.login_button.click()
    window = dialog.main_window
    form = AddOrderDialog(window.db, window)
    form.client_combo.setCurrentIndex(form.client_combo.findData(4))
    form.status_combo.setCurrentText(label)
    form.save_button.click()
    oid = form.order_id
    assert oid
    try:
        assert window.db.execute_query('SELECT status FROM orders WHERE order_id = %s', (oid,)) == [(code,)]
        window.show_orders(oid)
        table = window.orders_table
        assert table.item(table.currentRow(), 3).text() == label
    finally:
        with window.db.cursor() as cursor:
            cursor.execute('DELETE FROM orders WHERE order_id = %s', (oid,))


@requires_db
def test_admin_order_edit(dialog):
    from src.main_window import EditOrderDialog

    dialog.login_input.setText('test_user_01')
    dialog.login_button.click()
    window = dialog.main_window
    db = window.db
    oid = db.create_order(4, 'new')
    try:
        form = EditOrderDialog(db, window, oid)
        assert form.client_combo.currentData() == 4 and form.status_combo.currentData() == 'new'
        form.client_combo.setCurrentIndex(form.client_combo.findData(5))
        form.status_combo.setCurrentIndex(1)
        form.date_edit.setDate(form.date_edit.date().addDays(-1))
        form.save_button.click()
        day = form.date_edit.date().toPython()
        assert db.get_order(oid) == (day, 5, 'confirmed')
        with pytest.raises(PermissionError):
            db.update_order(2, oid, day, 4, 'new')
        with pytest.raises(ValueError):
            db.update_order(1, oid, day, -1, 'new')
        assert db.get_order(oid) == (day, 5, 'confirmed')
    finally:
        with db.cursor() as cursor:
            cursor.execute('DELETE FROM orders WHERE order_id = %s', (oid,))


@requires_db
def test_date_and_position_removal(dialog):
    from datetime import date
    from decimal import Decimal
    from src.database import OrderLine

    db = dialog.db
    sql = 'SELECT available_quantity FROM stock_items WHERE stock_item_id = 1'
    before = db.execute_query(sql)
    oid = db.create_order(4, 'new')
    try:
        db.update_order_date(1, oid, date(2026, 12, 24))
        assert db.get_order(oid) == (date(2026, 12, 24), 4, 'new')
        db.add_order_item(oid, OrderLine(1, 1, 1, 2, Decimal('1492.50')))
        key = db.get_order_items(oid, include_ids=True)[0][-1]
        with pytest.raises(PermissionError):
            db.remove_order_item(2, oid, key)
        with pytest.raises(ValueError):
            db.remove_order_item(1, oid, -1)
        assert db.get_order_items(oid)[0][4] == 2985
        db.remove_order_item(1, oid, key)
        assert db.get_order_items(oid) == []
        with pytest.raises(ValueError):
            db.remove_order_item(1, oid, key)
        assert db.execute_query(sql) == before
    finally:
        with db.cursor() as cursor:
            cursor.execute('DELETE FROM order_items WHERE order_id = %s', (oid,))
            cursor.execute('DELETE FROM orders WHERE order_id = %s', (oid,))


@requires_db
def test_delete_order_transaction(dialog, monkeypatch):
    from decimal import Decimal
    from src.database import OrderLine
    import psycopg

    db = dialog.db
    sql = 'SELECT available_quantity FROM stock_items WHERE stock_item_id = 1'
    before = db.execute_query(sql)
    oid = db.create_order(4, 'new')
    db.add_order_item(oid, OrderLine(1, 1, 1, 2, Decimal('1492.50')))
    with pytest.raises(PermissionError):
        db.delete_order(2, oid)
    with monkeypatch.context() as patch:
        patch.setattr(db, '_delete_order_lines', lambda *args: None)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            db.delete_order(1, oid)
    assert db.get_order(oid)[1] == 4 and len(db.get_order_items(oid)) == 1
    db.delete_order(1, oid)
    assert db.get_order_items(oid) == [] and db.execute_query(sql) == before
    with pytest.raises(ValueError):
        db.get_order(oid)


@requires_db
def test_refresh_selection_after_change(dialog, monkeypatch):
    from datetime import date
    from PySide6.QtCore import Qt

    dialog.login_input.setText('test_user_01')
    dialog.login_button.click()
    window = dialog.main_window
    rows = [(n, date.today(), 'Клиент', 0, 'new') for n in (33, 22, 11)]
    monkeypatch.setattr(window.db, 'get_orders', lambda: rows)
    monkeypatch.setattr(window.db, 'get_order_items', lambda oid: [])
    table = window.orders_table
    window.refresh_after_change(22)
    assert table.currentItem().data(Qt.UserRole) == 22
    rows.reverse()
    rows[1] = (22, date.today(), 'Клиент', 0, 'confirmed')
    window.refresh_after_change(22)
    assert table.item(table.currentRow(), 3).text() == 'В обработке'
    rows.pop(1)
    window.refresh_after_change(deleted_row=1)
    assert table.currentItem().data(Qt.UserRole) == 33
    rows.pop()
    window.refresh_after_change(deleted_row=1)
    assert table.currentItem().data(Qt.UserRole) == 11
    rows.clear()
    window.refresh_after_change(deleted_row=0)
    assert table.rowCount() == 0 and window.details_table.rowCount() == 0
    assert window.order_total_label.isHidden() and 'пока нет' in window.details_title.text()


@requires_db
def test_related_records_warnings(dialog, monkeypatch):
    from src.main_window import ProductCard
    from unittest.mock import Mock

    dialog.login_input.setText('test_user_01')
    dialog.login_button.click()
    window = dialog.main_window
    db = window.db
    oid, pid = db.execute_query(
        'SELECT order_id, product_id FROM order_items JOIN stock_items USING (stock_item_id) LIMIT 1'
    )[0]
    lines = db.get_order_items(oid)
    product = db.get_product_details(pid)
    warning = Mock()
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, 'warning', warning)
    monkeypatch.setattr(db, '_delete_order_lines', lambda *args: None)
    window.show_orders(oid)
    window.delete_selected.click()
    assert warning.call_args.args[2] == 'Заказ нельзя удалить: в нём есть позиции.'
    assert db.get_order_items(oid) == lines
    card = ProductCard(pid, window)
    card.delete_button.click()
    assert warning.call_args.args[2] == 'Товар нельзя удалить: он есть в заказах.'
    assert db.get_product_details(pid) == product
    assert db.get_order_items(oid) == lines
