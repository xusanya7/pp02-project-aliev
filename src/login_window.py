import psycopg
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout

from .database import DatabaseUnavailable
from .main_window import MainWindow, RESOURCES


def validate_login(raw: str) -> tuple[str | None, str | None]:
    """Проверить ввод до обращения к базе, сохранив регистр и внутренние пробелы."""
    if not raw:
        return None, 'Введите логин'
    login = raw.strip()
    if not login:
        return None, 'Введите логин (пробелы не считаются)'
    if len(login) < 3:
        return None, 'Логин должен содержать минимум 3 символа'
    return login, None


class LoginWindow(QDialog):
    def __init__(self, db, *, stock_lesson=False):
        """Настроить форму, кнопки и обработчики локального учебного входа."""
        super().__init__()
        self.db = db
        self.stock_lesson = stock_lesson
        self.user_id = None
        self.role_id = None
        self.main_window = None
        self.full_name = None
        self.setObjectName('loginWindow')
        self.setWindowTitle('Авторизация')
        self.resize(380, 230)
        self.setWindowIcon(QIcon(str(RESOURCES / 'icon.ico')))
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 15)
        layout.addWidget(QLabel('Учебный вход по логину'))
        label = QLabel('Логин:')
        self.login_input = QLineEdit()
        label.setBuddy(self.login_input)
        self.login_input.setPlaceholderText('Введите логин')
        layout.addWidget(label)
        layout.addWidget(self.login_input)

        actions = QHBoxLayout()
        self.login_button = QPushButton('Войти')
        self.login_button.setProperty('primary', True)
        self.login_button.setDefault(True)
        self.login_button.clicked.connect(self.check_login)
        guest = QPushButton('Гость')
        guest.clicked.connect(self.open_guest)
        cancel = QPushButton('Отмена')
        cancel.clicked.connect(self.reject)
        actions.addWidget(guest)
        actions.addWidget(self.login_button)
        actions.addWidget(cancel)
        layout.addLayout(actions)

    def check_login(self):
        """Проверить логин и открыть каталог с найденным профилем."""
        login, error = validate_login(self.login_input.text())
        if error:
            QMessageBox.critical(self, 'Ошибка', error)
            self.login_input.selectAll()
            self.login_input.setFocus()
            return
        try:
            result = self.db.find_profile(login)
            if result is None:
                QMessageBox.critical(self, 'Ошибка', 'Пользователь не найден')
                self.login_input.setFocus()
                self.login_input.selectAll()
                return
            window = MainWindow(
                self.db, user_id=result.user_id, role_id=result.role_id,
                full_name=result.full_name, role_name=result.role_name,
                stock_lesson=self.stock_lesson, highlight_price=self.stock_lesson,
            )
        except (DatabaseUnavailable, psycopg.Error):
            QMessageBox.critical(self, 'Ошибка базы данных', 'Подключение к PostgreSQL недоступно.')
            return
        self.user_id = result.user_id
        self.role_id = result.role_id
        self.full_name = result.full_name
        self.main_window = window
        QMessageBox.information(self, 'Информация', f'Добро пожаловать, {self.full_name}!')
        window.show()
        self.accept()

    def closeEvent(self, event):
        """Крестик открывает гостевой каталог. Отмена и Escape завершают вход."""
        if self.isVisible() and self.main_window is None:
            self.open_guest()
            if self.main_window is None:
                event.ignore()
                return
            event.accept()
            return
        super().closeEvent(event)

    def open_guest(self):
        """Открыть каталог без профиля и действий покупателя."""
        try:
            self.main_window = MainWindow(self.db, stock_lesson=self.stock_lesson, highlight_price=self.stock_lesson)
        except (DatabaseUnavailable, psycopg.Error):
            QMessageBox.critical(self, 'Ошибка базы данных', 'Подключение к PostgreSQL недоступно.')
            return
        self.main_window.show()
        self.accept()
