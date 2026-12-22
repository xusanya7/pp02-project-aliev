"""Встроенные ресурсы и записываемый каталог изображений."""
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths


def resource_path(name):
    root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
    return root / 'resources' / name


def image_folder():
    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    if not location:
        raise OSError('Каталог приложения недоступен')
    return Path(location).resolve() / 'images'
