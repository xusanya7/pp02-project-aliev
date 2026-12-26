from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout

from .discount import DISCOUNT_PERCENT


ORDER_STATUSES = {'new': 'Новый', 'confirmed': 'В обработке', 'completed': 'Завершён'}
STATUS_LABELS = {**ORDER_STATUSES, 'imported': 'Импортирован', 'cancelled': 'Отменён'}

SQL = Path(__file__).with_name('sql')
CATALOG_SELECT = (SQL / 'filter_catalog.sql').read_text(encoding='utf-8')
CATALOG_SQL = CATALOG_SELECT + ' ORDER BY product_id'
LOGIN_SQL = 'SELECT user_id, role_id FROM public.users WHERE login = %s'


class Product(NamedTuple):
    product_id: int
    name: str
    category: str
    manufacturer: str
    composition: str
    base_price: Decimal | None
    image_name: str | None
    quantity: int
    recent_orders: int


class OrderLine(NamedTuple):
    product_id: int
    variant_id: int
    stock_item_id: int
    quantity: int
    price: Decimal


class UserProfile(NamedTuple):
    user_id: int
    role_id: int
    last_name: str
    first_name: str
    patronymic: str | None
    role_name: str

    @property
    def full_name(self):
        """Собрать отображаемое ФИО без пропуска для отсутствующего отчества."""
        parts = (self.last_name, self.first_name, self.patronymic)
        return ' '.join(part.strip() for part in parts if part and part.strip())


class StockError(ValueError):
    """Выбранный вариант недоступен в запрошенном количестве."""


class DatabaseUnavailable(RuntimeError):
    pass


class Database:
    def __init__(self, **options):
        """Инициализировать пул подключений libpq для учебной базы."""
        self.connection_pool = None
        self.error = None
        try:
            self.connection_pool = ConnectionPool(
                kwargs={'connect_timeout': 5, **options}, min_size=1, max_size=5,
                open=False, timeout=5,
            )
            self.connection_pool.open(wait=True, timeout=5)
        except (psycopg.Error, PoolTimeout) as error:
            self.connection_pool = None
            self.error = error
            print('Ошибка подключения к PostgreSQL.')

    def get_connection(self):
        """Выдать соединение или None, если пул недоступен."""
        if self.connection_pool is None:
            return None
        return self.connection_pool.getconn()

    def release_connection(self, connection):
        """Вернуть соединение в пул после операции."""
        self.connection_pool.putconn(connection)

    def close_all(self):
        """Закрыть открытые подключения при завершении приложения."""
        if self.connection_pool is not None:
            self.connection_pool.close()
            self.connection_pool = None

    @contextmanager
    def cursor(self):
        """Управлять транзакцией и гарантировать возврат соединения."""
        connection = self.get_connection()
        if connection is None:
            raise DatabaseUnavailable('Подключение к PostgreSQL недоступно.')
        try:
            with connection.transaction(), connection.cursor() as cursor:
                yield cursor
        finally:
            self.release_connection(connection)

    def execute_query(self, sql, params=()):
        """Прочитать строки параметризованным запросом."""
        with self.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()

    def execute_update(self, sql, params=()):
        """Выполнить команду изменения и вернуть количество затронутых строк."""
        with self.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.rowcount

    @staticmethod
    def decrease_stock(cursor, line):
        """Заблокировать конкретный вариант до окончания транзакции заказа."""
        key = (line.stock_item_id, line.product_id, line.variant_id)
        cursor.execute(
            'SELECT available_quantity FROM public.stock_items '
            'WHERE stock_item_id = %s AND product_id = %s AND variant_id = %s FOR UPDATE',
            key,
        )
        row = cursor.fetchone()
        if row is None:
            raise StockError(f'Нет остатков для товара ID {line.product_id}.')
        if line.quantity < 1 or row[0] < line.quantity:
            raise StockError(f'Недостаточно товара (ID {line.product_id}). '
                             f'Доступно {row[0]} шт., заказано {line.quantity} шт.')
        cursor.execute(
            'UPDATE public.stock_items SET available_quantity = available_quantity - %s '
            'WHERE stock_item_id = %s AND product_id = %s AND variant_id = %s AND available_quantity >= %s',
            (line.quantity, *key, line.quantity),
        )
        if cursor.rowcount != 1:
            raise StockError(f'Не удалось обновить остаток товара ID {line.product_id}.')

    def save_order(self, user_id, lines):
        """Сохранить заказ целиком в одной транзакции psycopg."""
        if not user_id or not lines:
            raise ValueError('Укажите покупателя и состав заказа.')
        with self.cursor() as cursor:
            cursor.execute(
                'INSERT INTO public.orders (order_date, user_id, status) VALUES (%s, %s, %s) RETURNING order_id',
                (date.today(), user_id, 'new'),
            )
            order_id = cursor.fetchone()[0]
            # Общий порядок блокировок для заказов с пересекающимися позициями.
            for line in sorted(lines, key=lambda item: item.stock_item_id):
                self.decrease_stock(cursor, line)
                cursor.execute(
                    'INSERT INTO public.order_items (order_id, stock_item_id, quantity, unit_price) '
                    'VALUES (%s, %s, %s, %s)',
                    (order_id, line.stock_item_id, line.quantity, line.price),
                )
        return order_id

    def get_clients(self):
        return self.execute_query('''
            SELECT user_id, CONCAT_WS(' ', last_name, first_name, NULLIF(TRIM(middle_name), ''))
            FROM public.users WHERE role_id = 3 ORDER BY user_id
        ''')

    def create_order(self, client_id, status):
        if status not in ORDER_STATUSES:
            raise ValueError('Неизвестный статус')
        with self.cursor() as cursor:
            cursor.execute('''
                INSERT INTO public.orders (order_date, user_id, status)
                SELECT %s, user_id, %s FROM public.users WHERE user_id = %s AND role_id = 3
                RETURNING order_id
            ''', (date.today(), status, client_id))
            row = cursor.fetchone()
            if not row:
                raise ValueError('Клиент не найден')
            return row[0]

    def add_order_item(self, order_id, line):
        if not order_id:
            raise ValueError('Сначала создайте заказ.')
        with self.cursor() as cursor:
            cursor.execute('SELECT status FROM public.orders WHERE order_id = %s FOR UPDATE', (order_id,))
            order = cursor.fetchone()
            if not order or order[0] == 'cancelled':
                raise ValueError('Заказ отсутствует или отменён.')
            self.decrease_stock(cursor, line)
            cursor.execute(
                'INSERT INTO public.order_items (order_id, stock_item_id, quantity, unit_price) '
                'VALUES (%s, %s, %s, %s)',
                (order_id, line.stock_item_id, line.quantity, line.price),
            )

    def get_order(self, order_id):
        rows = self.execute_query(
            'SELECT order_date, user_id, status FROM public.orders WHERE order_id = %s', (order_id,)
        )
        if not rows:
            raise ValueError('Заказ не найден')
        return rows[0]

    @contextmanager
    def edit_order(self, actor_id, order_id):
        with self.cursor() as cursor:
            cursor.execute('SELECT role_id FROM public.users WHERE user_id = %s FOR SHARE', (actor_id,))
            if cursor.fetchone() != (1,):
                raise PermissionError('Требуются права администратора')
            cursor.execute('SELECT status FROM public.orders WHERE order_id = %s FOR UPDATE', (order_id,))
            row = cursor.fetchone()
            if not row:
                raise ValueError('Заказ не найден')
            yield cursor, row[0]

    def update_order(self, actor_id, order_id, order_date, client_id, status):
        with self.edit_order(actor_id, order_id) as (cursor, old_status):
            if status != old_status and (status not in ORDER_STATUSES or old_status == 'cancelled'):
                raise ValueError('Недопустимый статус')
            cursor.execute('''
                UPDATE public.orders SET order_date = %s, user_id = %s, status = %s
                WHERE order_id = %s AND EXISTS (
                    SELECT 1 FROM public.users WHERE user_id = %s AND role_id = 3
                )
            ''', (order_date, client_id, status, order_id, client_id))
            if not cursor.rowcount:
                raise ValueError('Клиент не найден')

    def update_order_date(self, actor_id, order_id, day):
        with self.edit_order(actor_id, order_id) as (cursor, _):
            cursor.execute('UPDATE public.orders SET order_date = %s WHERE order_id = %s', (day, order_id))

    def remove_order_item(self, actor_id, order_id, item_id):
        with self.edit_order(actor_id, order_id) as (cursor, status):
            if status == 'cancelled':
                raise ValueError('Заказ отменён')
            cursor.execute('''
                DELETE FROM public.order_items WHERE order_id = %s AND order_item_id = %s
                RETURNING stock_item_id, quantity
            ''', (order_id, item_id))
            line = cursor.fetchone()
            if not line:
                raise ValueError('Позиция не найдена')
            stock_id, quantity = line
            if status != 'imported':
                cursor.execute('''
                    UPDATE public.stock_items SET available_quantity = available_quantity + %s
                    WHERE stock_item_id = %s
                ''', (quantity, stock_id))

    @staticmethod
    def _delete_order_lines(cursor, order_id, status):
        cursor.execute('DELETE FROM public.order_items WHERE order_id = %s RETURNING stock_item_id, quantity',
                       (order_id,))
        if status not in ('cancelled', 'imported'):
            for stock_id, quantity in sorted(cursor.fetchall()):
                cursor.execute('UPDATE public.stock_items SET available_quantity = available_quantity + %s '
                               'WHERE stock_item_id = %s', (quantity, stock_id))

    def delete_order(self, actor_id, order_id):
        with self.edit_order(actor_id, order_id) as (cursor, status):
            self._delete_order_lines(cursor, order_id, status)
            cursor.execute('DELETE FROM public.orders WHERE order_id = %s', (order_id,))

    def get_orders(self):
        # Суммы рассчитаны по ценам на момент оформления.
        return self.execute_query('''
            SELECT o.order_id, o.order_date,
                   COALESCE(NULLIF(TRIM(CONCAT_WS(' ', u.last_name, u.first_name,
                                                  NULLIF(TRIM(u.middle_name), ''))), ''), 'Клиент не указан'),
                   COALESCE(SUM(i.quantity * i.unit_price), 0), o.status
            FROM public.orders o
            LEFT JOIN public.users u USING (user_id)
            LEFT JOIN public.order_items i USING (order_id)
            GROUP BY o.order_id, u.last_name, u.first_name, u.middle_name
            ORDER BY o.order_date DESC, o.order_id DESC
        ''')

    def get_order_items(self, order_id, *, include_ids=False):
        rows = self.execute_query('''
            SELECT COALESCE(p.product_name, 'Товар удалён'), v.variant_name,
                   i.quantity, i.unit_price, COALESCE(SUM(i.quantity * i.unit_price) OVER (), 0), i.order_item_id
            FROM public.order_items i
            LEFT JOIN public.stock_items s USING (stock_item_id)
            LEFT JOIN public.products p USING (product_id)
            LEFT JOIN public.variants v USING (variant_id)
            WHERE i.order_id = %s ORDER BY i.order_item_id
        ''', (order_id,))

        return rows if include_ids else [row[:-1] for row in rows]

    def get_products(self, *, category=None, search='', manufacturer=None, sort=0):
        """Получить каталог с общим набором параметризованных условий."""
        # Для одинаковых цен порядок стабилен при смене фильтров.
        if sort == 1:
            query = CATALOG_SELECT + ' ORDER BY final_price ASC NULLS LAST, product_id'
        elif sort == 2:
            query = CATALOG_SELECT + ' ORDER BY final_price DESC NULLS LAST, product_id'
        elif sort == 3:
            query = CATALOG_SELECT + ' ORDER BY product_name COLLATE "unicode", product_id'
        elif sort == 0:
            query = CATALOG_SQL
        else:
            raise ValueError('Неизвестный режим сортировки каталога')
        literal = search.strip().replace('!', '!!').replace('%', '!%').replace('_', '!_')
        params = dict(category=category, manufacturer=manufacturer, pattern=f'%{literal}%',
                      discount=DISCOUNT_PERCENT)
        return [Product(*row) for row in self.execute_query(query, params)]

    def delete_product(self, product_id):
        """Удалить модель и варианты атомарно. Заказы защищены внешним ключом."""
        with self.cursor() as cursor:
            cursor.execute('SELECT product_id FROM public.products WHERE product_id = %s FOR UPDATE',
                           (product_id,))
            if cursor.fetchone() is None:
                return False
            cursor.execute('DELETE FROM public.stock_items WHERE product_id = %s', (product_id,))
            cursor.execute('DELETE FROM public.products WHERE product_id = %s', (product_id,))
            if cursor.rowcount != 1:
                raise DatabaseUnavailable('Товар не удалён.')
        return True

    def get_product_details(self, product_id):
        return self.execute_query('''
            SELECT p.product_name, p.description, p.image_name, s.stock_item_id,
                   s.variant_id, v.variant_name, s.available_quantity, s.current_price,
                   NOT EXISTS (
                       SELECT 1 FROM public.stock_items t
                       JOIN public.order_items i USING (stock_item_id)
                       JOIN public.orders o USING (order_id)
                       WHERE t.product_id = p.product_id AND o.status <> 'cancelled'
                         AND o.order_date >= date_trunc('month', CURRENT_DATE) - INTERVAL '1 month'
                         AND o.order_date < date_trunc('month', CURRENT_DATE)
                   ) AS discounted
            FROM public.products p
            LEFT JOIN public.stock_items s USING (product_id)
            LEFT JOIN public.variants v USING (variant_id)
            WHERE p.product_id = %s ORDER BY s.variant_id
        ''', (product_id,))

    def get_categories(self):
        """Загрузить названия категорий, представленных в каталоге."""
        return [row[0] for row in self.execute_query("""
            SELECT DISTINCT c.category_name
            FROM public.categories AS c JOIN public.products AS p USING (category_id)
            ORDER BY c.category_name
        """)]

    def get_manufacturers(self):
        """Загрузить варианты фильтра по производителю."""
        return [row[0] for row in self.execute_query("""
            SELECT DISTINCT manufacturer FROM public.products ORDER BY manufacturer
        """)]

    def find_profile(self, login):
        """Получить полный профиль локального учебного пользователя."""
        sql = """
            SELECT u.user_id, u.role_id, u.last_name, u.first_name, u.middle_name, r.role_name
            FROM public.users AS u JOIN public.roles AS r USING (role_id)
            WHERE u.login = %s
              AND (inet_server_addr() IS NULL OR inet_server_addr() <<= '127.0.0.0/8'::inet
                   OR inet_server_addr() = '::1'::inet)
        """
        with self.cursor() as cursor:
            cursor.execute(sql, (login,))
            record = cursor.fetchone()
        return UserProfile(*record) if record is not None else None

    def find_user(self, login):
        """Получить идентификаторы пользователя и роли по логину."""
        with self.cursor() as cursor:
            cursor.execute(LOGIN_SQL, (login,))
            return cursor.fetchone()
