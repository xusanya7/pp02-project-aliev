"""Opt-in integration tests. Changes are rolled back after each test."""
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
import os

import psycopg2
from psycopg2.extras import RealDictCursor
import pytest

from src.app.store import Store


@pytest.fixture
def store():
    if os.getenv("UP11_RUN_DATABASE_TESTS") != "1":
        pytest.skip("Для проверки требуется импортированная локальная PostgreSQL.")
    connection = psycopg2.connect(
        host=os.getenv("PGHOST", "127.0.0.1"), dbname=os.getenv("PGDATABASE", "mir_rybalki"),
        connect_timeout=5,
    )
    data = Store()

    @contextmanager
    def transaction():
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SAVEPOINT operation")
            try:
                yield cursor
            except Exception:
                cursor.execute("ROLLBACK TO SAVEPOINT operation")
                raise
            finally:
                cursor.execute("RELEASE SAVEPOINT operation")

    data.transaction = transaction
    try:
        yield data
    finally:
        connection.rollback()
        connection.close()


def test_users_and_catalog(store):
    assert store.login("test_user_01").role == "Администратор"
    assert store.login("test_user_02").role == "Менеджер"
    user = store.login("test_user_04")
    assert user.role == "Авторизованный пользователь"
    assert user.id in {row["user_id"] for row in store.clients(store.login("test_user_02"))}
    with pytest.raises(ValueError):
        store.login("unknown-login")
    assert len(store.catalog(None, "гость", "Поплавки", 2)) == 31
    rows = store.catalog(user, "поплавок", "Поплавки", 1)
    assert rows and [r["base_price"] for r in rows] == sorted(r["base_price"] for r in rows)
    stock = {r["product_name"]: r["quantity"] for r in rows}
    assert [stock[f"Поплавок {name}"] for name in ("Волна", "Лайт", "Классик", "Берег")] == [4, 3, 2, 0]


def test_checkout_and_restoring_stock(store):
    client, admin = store.login("test_user_04"), store.login("test_user_01")
    manager = store.login("test_user_02")
    item = store.stock(1)[0]
    key, price = item["stock_item_id"], item["current_price"]

    def quantity():
        return next(r["available_quantity"] for r in store.stock(1) if r["stock_item_id"] == key)

    before = quantity()
    with pytest.raises(PermissionError):
        store.checkout(None, {key: (1, price)})
    with pytest.raises(ValueError):
        store.checkout(client, {key: (0, price)})
    with pytest.raises(ValueError):
        store.checkout(client, {key: (before + 1, price)})
    with pytest.raises(ValueError):
        store.checkout(client, {key: (1, price + Decimal("1.00"))})
    assert quantity() == before

    order = store.checkout(manager, {key: (1, price)}, client_id=client.id)
    assert quantity() == before - 1
    assert store.items(admin, order)[0]["unit_price"] == price
    with pytest.raises(PermissionError):
        store.orders(client)
    with pytest.raises(PermissionError):
        store.change_date(manager, order, date(2026, 1, 1))
    store.change_date(admin, order, date(2026, 1, 1))
    assert next(r["order_date"] for r in store.orders(manager) if r["order_id"] == order) == date(2026, 1, 1)
    line = store.items(admin, order)[0]["order_item_id"]
    with pytest.raises(ValueError):
        store.delete(admin, order, line)
    store.delete(admin, order, line, allow_last=True)
    assert quantity() == before
