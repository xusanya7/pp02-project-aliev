import psycopg
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget

from .database import DatabaseUnavailable
from .main_window import MainWindow, RESOURCES


class LoginWindow(QWidget):
    def __init__(self, db, *, stock_lesson=False):
        """Настроить форму, кнопки и обработчики локального учебного входа."""
        super().__init__()
        self.db = db
        self.stock_lesson = stock_lesson
        self.user_id = None
        self.role_id = None
        self.main_window = None
        self.full_name = None
        self._cancelled = False
        self.setObjectName('loginWindow')
        self.setWindowTitle('Мир рыбалки — Авторизация')
        self.resize(380, 230)
        self.setWindowIcon(QIcon(str(RESOURCES / 'icon.ico')))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 15)
        layout.addWidget(QLabel('Учебный вход по логину'))
        label = QLabel('Логин')
        self.login_input = QLineEdit()
        label.setBuddy(self.login_input)
        self.login_input.setPlaceholderText('Введите логин')
        layout.addWidget(label)
        layout.addWidget(self.login_input)
        self.login_input.returnPressed.connect(self.check_login)
        actions = QHBoxLayout()
        submit = QPushButton('Войти')
        submit.setProperty('primary', True)
        submit.clicked.connect(self.check_login)
        guest = QPushButton('Гость')
        guest.clicked.connect(self.open_guest)
        cancel = QPushButton('Отмена')
        cancel.clicked.connect(self.cancel)
        actions.addWidget(guest)
        actions.addWidget(submit)
        actions.addWidget(cancel)
        layout.addLayout(actions)

    def check_login(self):
        """Проверить логин и открыть каталог с найденным профилем."""
        login = self.login_input.text().strip()
        if not login:
            QMessageBox.warning(self, 'Проверка логина', 'Введите логин.')
            self.login_input.setFocus()
            return
        try:
            result = self.db.find_profile(login)
            if result is None:
                QMessageBox.warning(self, 'Проверка логина', 'Логин не найден.')
                return
            window = MainWindow(self.db, role_id=result.role_id, full_name=result.full_name, role_name=result.role_name,
                                stock_lesson=self.stock_lesson, highlight_price=self.stock_lesson)
        except (DatabaseUnavailable, psycopg.Error):
            QMessageBox.critical(self, 'Ошибка базы данных', 'Подключение к PostgreSQL недоступно.')
            return
        self.user_id = result.user_id
        self.role_id = result.role_id
        self.full_name = result.full_name
        self.main_window = window
        window.show()
        self.close()

    def open_guest(self):
        """Открыть каталог без профиля и действий покупателя."""
        try:
            self.main_window = MainWindow(self.db, stock_lesson=self.stock_lesson, highlight_price=self.stock_lesson)
        except (DatabaseUnavailable, psycopg.Error):
            QMessageBox.critical(self, 'Ошибка базы данных', 'Подключение к PostgreSQL недоступно.')
            return
        self.main_window.show()
        self.close()

    def cancel(self):
        """Закрыть форму с явным отказом от входа."""
        self._cancelled = True
        self.close()

    def closeEvent(self, event):
        """Преобразовать закрытие пустой формы в гостевой вход."""
        if self._cancelled or self.main_window is not None or self.login_input.text().strip():
            event.accept()
            return
        try:
            self.main_window = MainWindow(self.db, stock_lesson=self.stock_lesson, highlight_price=self.stock_lesson)
        except (DatabaseUnavailable, psycopg.Error):
            event.accept()
            return
        self.main_window.show()
        event.accept()
