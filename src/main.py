import argparse
import logging
import sys
from pathlib import Path

if __name__ == '__main__' and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = 'src'


import psycopg
from PySide6.QtWidgets import QApplication, QMessageBox

from .database import Database, DatabaseUnavailable
from .login_window import LoginWindow
from .main_window import ConnectionWindow, MainWindow, configure_application


def main():
    """Запустить форму входа или выбранный учебный режим каталога."""
    parser = argparse.ArgumentParser(description='Учебный каталог «Мир рыбалки»')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--catalog', action='store_true', help='каталог для упражнений 33–34')
    mode.add_argument('--overview', action='store_true', help='проверка соединения для упражнения 32')
    mode.add_argument('--review-sales', action='store_true', help='учебный вход с демонстрацией скидок и нулевого остатка')
    parser.add_argument('--category', help='начальный фильтр каталога')
    parser.add_argument('--only', type=int, nargs='+', default=(), help='показать выбранные ID товаров')
    parser.add_argument('--discount-colors', action='store_true', help='режим проверки подсветки для пары 38')
    parser.add_argument('--stock-lesson', action='store_true', help='голубая карточка без остатка для пары 40')
    parser.add_argument('--log-file', help='путь журнала недоступных фотографий')
    args = parser.parse_args()
    logging.basicConfig(filename=args.log_file, encoding='utf-8' if args.log_file else None,
                        level=logging.WARNING, format='%(levelname)s %(message)s')

    app = QApplication(sys.argv[:1])
    configure_application(app)
    db = Database()
    app.aboutToQuit.connect(db.close_all)
    try:
        if args.overview:
            window = ConnectionWindow(db)
        elif args.catalog or args.stock_lesson:
            window = MainWindow(
                db, category=args.category, product_ids=args.only,
                highlight_price=args.discount_colors or args.stock_lesson, stock_lesson=args.stock_lesson,
            )
        else:
            window = LoginWindow(db, stock_lesson=args.review_sales)
    except (DatabaseUnavailable, psycopg.Error):
        QMessageBox.critical(None, 'Ошибка базы данных', 'Подключение к PostgreSQL недоступно.')
        db.close_all()
        return 2
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
