"""Проверка сообщений PostgreSQL при открытии соединения."""
from unittest.mock import patch

import pytest
from psycopg2 import OperationalError

from src.app.store import ConnectionFailure, Store


def test_localized_password_error_on_windows():
    message = 'ВАЖНО: пользователь "postgres" не прошёл проверку подлинности (по паролю)'
    with pytest.raises(UnicodeDecodeError) as original:
        message.encode("cp1251").decode("utf-8")
    store = Store()
    with patch("src.app.store.SimpleConnectionPool", side_effect=original.value):
        with pytest.raises(ConnectionFailure, match="Пароль подключения PostgreSQL"):
            store.categories()
    assert store.pool is None


def test_missing_database_is_not_a_password_error():
    error = OperationalError('FATAL: database "mir_rybalki" does not exist')
    with patch("src.app.store.SimpleConnectionPool", side_effect=error):
        with pytest.raises(ConnectionFailure, match="База данных не найдена"):
            Store().categories()
