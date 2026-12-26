"""Генерирует assets/icon.ico и icon.png из программной иконки темы.

Нужен сборке на GitHub Actions: бинарную иконку в репозиторий не кладём,
а PyInstaller на Windows хочет .ico для .exe.
"""
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

import theme

if __name__ == "__main__":
    qa = QApplication(sys.argv)
    icon = theme.make_app_icon()
    assets = Path(__file__).parent / "assets"
    assets.mkdir(exist_ok=True)
    ok_ico = icon.pixmap(256, 256).save(str(assets / "icon.ico"), "ICO")
    ok_png = icon.pixmap(512, 512).save(str(assets / "icon.png"), "PNG")
    print("icon.ico:", ok_ico, "icon.png:", ok_png)
    sys.exit(0 if ok_ico and ok_png else 1)
