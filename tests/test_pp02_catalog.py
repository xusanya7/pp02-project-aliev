"""Проверки каталога на отдельной учебной базе варианта 15."""
from decimal import Decimal
import os

import psycopg
import pytest
from PySide6.QtWidgets import QApplication, QLabel

from src.database import CATALOG_SQL, Database, Product
from src.discount import calculate_price
from src.main_window import MainWindow, configure_application, create_card

pytestmark = pytest.mark.skipif(
    os.getenv("PP02_TEST_DB") != "1", reason="Укажите выделенную БД и PP02_TEST_DB=1"
)


@pytest.mark.parametrize("day, status, expected", [
    ("-1 month", "new", 1),
    ("-1 day", "completed", 1),
    ("0 days", "new", 0),
    ("-1 month -1 day", "new", 0),
    ("-1 day", "cancelled", 0),
])
def test_previous_month(day, status, expected):
    """Заказ любой модификации влияет на всю модель, но не на базовую цену."""
    with psycopg.connect() as conn, conn.transaction(force_rollback=True):
        with conn.cursor() as cur:
            cur.execute("UPDATE orders SET status='cancelled'")
            cur.execute("""
                INSERT INTO orders (user_id, order_date, status)
                VALUES (4, date_trunc('month', CURRENT_DATE) + %s::interval, %s)
                RETURNING order_id
            """, (day, status))
            order = cur.fetchone()[0]
            cur.execute("""
                INSERT INTO order_items (order_id, stock_item_id, quantity, unit_price)
                SELECT %s, stock_item_id, 1, current_price FROM stock_items
                WHERE product_id=1 AND variant_id IN (2, 3)
            """, (order,))
            assert cur.rowcount == 2
            cur.execute(CATALOG_SQL, dict(category=None, manufacturer=None, pattern="%",
                                          sort=0, discount=25))
            model = Product(*cur.fetchone())
            assert model.product_id == 1
            assert model.recent_orders == expected
            assert calculate_price(model.base_price, 0 if expected else 25) == (
                Decimal("1990.00") if expected else Decimal("1492.50")
            )
            assert model.base_price == Decimal("1990.00")


def test_catalog_cards():
    app = QApplication.instance() or QApplication([])
    configure_application(app)
    db = Database()
    try:
        assert db.find_profile('test_user_04').role_id == 3
        assert db.find_profile('unknown') is None
        products = db.get_products()
        assert len(products) == 31
        quantities = dict(db.execute_query(
            "SELECT product_id, sum(available_quantity) FROM stock_items GROUP BY product_id"
        ))
        assert {p.product_id: p.quantity for p in products} == quantities
        assert calculate_price('10.02', 25) == Decimal('7.52')
        for model, stock in zip(products[-4:], (4, 3, 2, 0), strict=True):
            assert model.quantity == stock
            card = create_card(model)
            assert str(stock) in card.findChild(QLabel, 'totalStock').text()
            card.resize(880, 128)
            card.ensurePolished()
            bg = card.grab().toImage().pixelColor(8, 8).name()
            assert bg == ('#ff8080' if stock <= 3 else '#ffffff')
            assert card.property('lowStock') == (stock <= 3)
            image = next(x for x in card.findChildren(QLabel) if x.property('fallback') is not None)
            assert image.property('fallback') == (model.product_id == 31)
            assert not image.pixmap().isNull()
    finally:
        db.close_all()

def test_rounding_preserves_discount_label():
    app = QApplication.instance() or QApplication([])
    configure_application(app)
    model = Product(1, 'Поплавок', 'Снасти', 'Клёв', 'Пластик', Decimal('10.02'), None, 4, 0)
    card = create_card(model)
    assert card.findChild(QLabel, 'discount').text() == '−25%'
    assert card.findChild(QLabel, 'price').text() == '7.52 ₽'
    regular = create_card(model._replace(recent_orders=1))
    assert regular.findChild(QLabel, 'discount') is None
    assert regular.findChild(QLabel, 'price').text() == '10.02 ₽'


@pytest.fixture
def catalog():
    app = QApplication.instance() or QApplication([])
    db = Database()
    try:
        window = MainWindow(db)
        window.show()
        yield window
        window.close()
        app.processEvents()
    finally:
        db.close_all()


def test_catalog_search(catalog):
    field = catalog.search_input
    assert field.placeholderText() == "Поиск..."
    for query in ("форма", "Форма", "xyz", "%", "_"):
        field.setText(query)
        assert not catalog.products
        assert catalog.scroll.widget().findChild(QLabel, "emptyResults") is not None
    for query in ("Берег", "  бЕрЕг  "):
        field.setText(query)
        assert len(catalog.products) == 3
        assert all("Берег" in p.name for p in catalog.products)
    field.setText("Длина 2,1")
    assert len(catalog.products) == 8
    assert all("Длина" not in p.name for p in catalog.products)
    field.setText("   ")
    assert len(catalog.products) == 31
    field.clear()
    assert len(catalog.products) == 31
    assert catalog.scroll.widget().findChild(QLabel, "emptyResults") is None


def test_category_filter(catalog):
    combo = catalog.categories
    assert combo.itemText(0) == "Все категории" and combo.itemData(0) is None
    original = catalog.products
    assert [combo.itemData(i) for i in range(1, combo.count())] == catalog.db.get_categories()
    for i in range(1, combo.count()):
        combo.setCurrentIndex(i)
        assert catalog.products == [p for p in original if p.category == combo.currentData()]
    combo.setCurrentIndex(0)
    assert catalog.products == original


def test_clear_category_preserves_search_and_sort(catalog):
    catalog.search_input.setText("Берег")
    catalog.sort.setCurrentIndex(2)
    found = catalog.products
    assert len(found) == 3
    assert found[0].base_price > found[-1].base_price
    catalog.categories.setCurrentText("Леска")
    assert [p.name for p in catalog.products] == ["Леска Берег"]
    catalog.categories.setCurrentIndex(0)
    assert catalog.products == found
    assert catalog.search_input.text() == "Берег" and catalog.sort.currentIndex() == 2
    with pytest.raises(ValueError):
        catalog.db.get_products(sort=99)


@pytest.mark.parametrize("direction, sign", [("По возрастанию", 1), ("По убыванию", -1)])
def test_price_order(catalog, direction, sign):
    def key(product):
        price = calculate_price(product.base_price, 0 if product.recent_orders else 25)
        return price * sign, product.product_id

    original = catalog.products
    catalog.sort.setCurrentText(direction)
    assert catalog.products == sorted(original, key=key)
    catalog.search_input.setText("Берег")
    catalog.categories.setCurrentText("Леска")
    assert [p.name for p in catalog.products] == ["Леска Берег"]
    catalog.categories.setCurrentIndex(0)
    assert catalog.products == sorted([p for p in original if "Берег" in p.name], key=key)
    assert catalog.sort.currentText() == direction
