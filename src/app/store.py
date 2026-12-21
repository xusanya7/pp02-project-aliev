"""Operations for the training sales database."""
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal

from psycopg2 import OperationalError
from psycopg2.extras import RealDictCursor
from psycopg2.pool import SimpleConnectionPool


CLIENT_ROLES = ("Авторизованный пользователь", "Клиент")


class ConnectionFailure(Exception):
    """Безопасное сообщение для окна подключения без параметров и пароля."""


def connection_message(error):
    """На Windows libpq может вернуть сообщение об отказе в кодировке CP1251."""
    if isinstance(error, UnicodeDecodeError):
        detail = error.object.decode("cp1251", errors="replace").lower()
    else:
        detail = str(error).lower()
    if any(fragment in detail for fragment in (
        "password authentication failed", "не прошёл проверку подлинности",
        "не прошел проверку подлинности", "no password supplied",
    )):
        return ("PostgreSQL требует верный пароль. Нажмите «Пароль подключения "
                "PostgreSQL» и введите пароль пользователя базы данных.")
    if ("database " in detail and "does not exist" in detail
            or "база данных" in detail and "не существует" in detail):
        return "База данных не найдена. Проверьте имя базы и порт PostgreSQL."
    return "Не удалось подключиться к PostgreSQL. Проверьте сервер, порт и параметры входа."


@dataclass(frozen=True)
class User:
    id: int
    name: str
    role: str

    @property
    def staff(self):
        return self.role in {"Менеджер", "Администратор"}


class Store:
    def __init__(self, **config):
        self.config = config
        self.pool = None

    @contextmanager
    def transaction(self):
        try:
            if self.pool is None:
                self.pool = SimpleConnectionPool(1, 4, connect_timeout=5, **self.config)
            connection = self.pool.getconn()
        except (UnicodeDecodeError, OperationalError) as error:
            raise ConnectionFailure(connection_message(error)) from None
        try:
            with connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
                yield cursor
        finally:
            self.pool.putconn(connection, close=bool(connection.closed))

    def close(self):
        if self.pool is not None:
            self.pool.closeall()
            self.pool = None

    def read(self, sql, params=()):
        with self.transaction() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()

    def login(self, login):
        matches = self.read("""
            SELECT u.user_id AS id, concat_ws(' ', last_name, first_name, patronymic) AS name,
                   role_name AS role
            FROM public.users u JOIN public.roles USING (role_id)
            WHERE login = %s
        """, (login.strip(),))
        if not matches:
            raise ValueError("Такой логин не найден.")
        return User(**matches[0])

    def catalog(self, user, search="", category="", order=0):
        if not user:
            search, category, order = "", "", 0
        return self.read("""
            SELECT p.product_id, p.product_name, p.manufacturer, p.image_name,
                   p.description, p.composition, c.category_name, c.subcategory_name,
                   min(s.current_price) AS base_price,
                   coalesce(sum(s.available_quantity), 0) AS quantity
            FROM public.products p
            JOIN public.categories c USING (category_id)
            LEFT JOIN public.stock_items s USING (product_id)
            WHERE strpos(lower(p.product_name COLLATE "unicode"), lower(%s COLLATE "unicode")) > 0 OR %s = ''
            GROUP BY p.product_id, c.category_id
            HAVING %s = '' OR c.category_name = %s
            ORDER BY CASE WHEN %s = 1 THEN min(s.current_price) END ASC NULLS LAST,
                     CASE WHEN %s = 2 THEN min(s.current_price) END DESC NULLS LAST,
                     p.product_name, p.product_id
        """, (search, search, category, category, order, order))

    def categories(self):
        return self.read("SELECT DISTINCT category_name FROM public.categories ORDER BY category_name")

    def stock(self, product_id):
        return self.read("""
            SELECT stock_item_id, variant_name, current_price, available_quantity
            FROM public.stock_items JOIN public.variants USING (variant_id)
            WHERE product_id = %s ORDER BY variant_name
        """, (product_id,))

    def clients(self, user):
        if not user or not user.staff:
            raise PermissionError("Выбор клиента доступен сотруднику.")
        return self.read("""
            SELECT user_id, concat_ws(' ', last_name, first_name, patronymic) AS name
            FROM public.users JOIN public.roles USING (role_id)
            WHERE role_name IN %s ORDER BY name, user_id
        """, (CLIENT_ROLES,))

    def checkout(self, user, cart, client_id=None):
        if user is None or (client_id is not None and not user.staff):
            raise PermissionError("Войдите с подходящей ролью для оформления заказа.")
        if not cart or any(type(qty) is not int or qty <= 0 for qty, _ in cart.values()):
            raise ValueError("Корзина должна содержать позиции с положительным количеством.")
        with self.transaction() as cursor:
            if client_id is not None:
                cursor.execute("""
                    SELECT 1 FROM public.users JOIN public.roles USING (role_id)
                    WHERE user_id = %s AND role_name IN %s
                """, (client_id, CLIENT_ROLES))
                if not cursor.fetchone():
                    raise ValueError("Клиент не найден.")
            cursor.execute("""
                INSERT INTO public.orders (user_id, status) VALUES (%s, 'confirmed')
                RETURNING order_id
            """, (user.id if client_id is None else client_id,))
            order_id = cursor.fetchone()["order_id"]
            for stock_id, (qty, quoted_price) in sorted(cart.items()):
                cursor.execute("""
                    UPDATE public.stock_items SET available_quantity = available_quantity - %s
                    WHERE stock_item_id = %s AND available_quantity >= %s
                    RETURNING current_price
                """, (qty, stock_id, qty))
                updated = cursor.fetchone()
                if not updated:
                    raise ValueError(f"Недостаточно товара для позиции № {stock_id}.")
                if updated["current_price"] != Decimal(quoted_price):
                    raise ValueError("Цена изменилась. Удалите позицию из корзины и добавьте по новой цене.")
                cursor.execute("""
                    INSERT INTO public.order_items (order_id, stock_item_id, quantity, unit_price)
                    VALUES (%s, %s, %s, %s)
                """, (order_id, stock_id, qty, updated["current_price"]))
            return order_id

    @staticmethod
    def require_staff(user, admin=False):
        if not user or not user.staff or (admin and user.role != "Администратор"):
            raise PermissionError("Эта операция недоступна для вашей роли.")

    def orders(self, user):
        self.require_staff(user)
        return self.read("""
            SELECT o.order_id, o.order_date, concat_ws(' ', last_name, first_name, patronymic) AS client,
                   sum(i.quantity * i.unit_price) AS total
            FROM public.orders o JOIN public.users u USING (user_id)
            JOIN public.order_items i USING (order_id)
            GROUP BY o.order_id, u.user_id ORDER BY o.order_id
        """)

    def items(self, user, order_id):
        self.require_staff(user)
        return self.read("""
            SELECT i.order_item_id, p.product_name, p.manufacturer, v.variant_name,
                   i.quantity, i.unit_price, i.quantity * i.unit_price AS total
            FROM public.order_items i JOIN public.stock_items s USING (stock_item_id)
            JOIN public.products p USING (product_id) JOIN public.variants v USING (variant_id)
            WHERE i.order_id = %s ORDER BY i.order_item_id
        """, (order_id,))

    def change_date(self, user, order_id, date):
        self.require_staff(user, admin=True)
        with self.transaction() as cursor:
            cursor.execute("UPDATE public.orders SET order_date = %s WHERE order_id = %s", (date, order_id))
            if not cursor.rowcount:
                raise ValueError("Заказ больше не существует.")

    def delete(self, user, order_id, line_id=None, allow_last=False):
        self.require_staff(user, admin=line_id is not None)
        with self.transaction() as cursor:
            cursor.execute("SELECT order_id FROM public.orders WHERE order_id = %s FOR UPDATE", (order_id,))
            if not cursor.fetchone():
                raise ValueError("Заказ больше не существует.")
            cursor.execute("""
                SELECT order_item_id, stock_item_id, quantity FROM public.order_items
                WHERE order_id = %s ORDER BY stock_item_id, order_item_id
            """, (order_id,))
            items = cursor.fetchall()
            selected = [row for row in items if line_id is None or row["order_item_id"] == line_id]
            if line_id is not None and not selected:
                raise ValueError("Строка заказа больше не существует.")
            if line_id is not None and len(items) == 1 and not allow_last:
                raise ValueError("Удаление последней строки требует подтверждения удаления заказа.")
            for row in selected:
                cursor.execute("""
                    UPDATE public.stock_items SET available_quantity = available_quantity + %s
                    WHERE stock_item_id = %s
                """, (row["quantity"], row["stock_item_id"]))
                cursor.execute("DELETE FROM public.order_items WHERE order_item_id = %s", (row["order_item_id"],))
            if len(selected) == len(items):
                cursor.execute("DELETE FROM public.orders WHERE order_id = %s", (order_id,))
