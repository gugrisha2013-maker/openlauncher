"""Оформление: темы, стили, иконка приложения, мелкие помощники."""
import sys

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QGraphicsOpacityEffect

THEMES = {
    "dark": dict(bg="#13151a", side="#0e1014", panel="#1a1d24", card="#1d2028", border="#2a2e38",
                 btn="#272b35", hover="#323746", text="#e8eaee", muted="#8b91a1", danger="#c0444b"),
    "amoled": dict(bg="#000000", side="#000000", panel="#0a0a0a", card="#0f0f0f", border="#1f1f1f",
                   btn="#171717", hover="#232323", text="#eeeeee", muted="#7c7c7c", danger="#c0444b"),
    "light": dict(bg="#f2f3f6", side="#e7e9ee", panel="#ffffff", card="#ffffff", border="#d6d9e0",
                  btn="#e3e6ec", hover="#d6dae2", text="#1b1d22", muted="#6b7080", danger="#d9534f"),
}
THEME_NAMES = {"dark": "Тёмная", "amoled": "AMOLED (чёрная)", "light": "Светлая"}
ACCENTS = {"Зелёный": "#2fa36b", "Синий": "#3b82f6", "Фиолетовый": "#8b5cf6",
           "Оранжевый": "#f59e0b", "Красный": "#ef4444", "Розовый": "#ec4899"}

TEMPLATE = """
* { font-size: @px@px; }
QMainWindow, QDialog { background: @bg@; }
QWidget { color: @text@; }
QLabel, QCheckBox { background: transparent; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QStackedWidget, QTabWidget::pane { background: transparent; border: none; }

QFrame#sidebar { background: @side@; border-right: 1px solid @border@; }
QFrame#card { background: @card@; border: 1px solid @border@; border-radius: 14px; }
QFrame#card:hover { border-color: @acc@; }
QFrame#row { background: @card@; border: 1px solid @border@; border-radius: 10px; }
QFrame#dock { background: @side@; border-top: 1px solid @border@; }
QFrame#panelbox { background: @panel@; border: 1px solid @border@; border-radius: 12px; }

QLabel#h1 { font-size: @h1@px; font-weight: 800; }
QLabel#h2 { font-size: @h2@px; font-weight: 700; }
QLabel#muted { color: @muted@; }
QLabel#small { color: @muted@; font-size: @small@px; }
QLabel#error { color: #ff6b6b; font-size: @small@px; }
QLabel#badge { background: @acc_soft@; color: @acc@; border-radius: 8px; padding: 2px 8px;
               font-size: @small@px; font-weight: 700; }
QLabel#warnbadge { background: rgba(245,158,11,45); color: #f59e0b; border-radius: 8px; padding: 2px 8px;
                   font-size: @small@px; font-weight: 700; }
QLabel#emptyIcon { background: @panel@; border: 1px solid @border@; border-radius: 40px; font-size: 32px;
                   color: @muted@; }

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QListWidget {
    background: @panel@; border: 1px solid @border@; border-radius: 10px; padding: 7px 10px; color: @text@; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus { border-color: @acc@; }
QLineEdit:disabled, QSpinBox:disabled { color: @muted@; }
QComboBox::drop-down { border: none; width: 22px; }
QSpinBox { padding-right: 10px; }
QSpinBox::up-button, QSpinBox::down-button { width: 0; border: none; }
QComboBox QAbstractItemView { background: @panel@; color: @text@; border: 1px solid @border@;
                              selection-background-color: @acc@; selection-color: white; }
QListWidget::item { padding: 8px; border-radius: 8px; }
QListWidget::item:selected { background: @acc@; color: white; }

QPushButton { background: @btn@; border: none; border-radius: 10px; padding: 8px 16px; color: @text@; }
QPushButton:hover { background: @hover@; }
QPushButton:disabled { color: @muted@; background: @panel@; }
QPushButton[primary="true"] { background: @acc@; color: white; font-weight: 700; }
QPushButton[primary="true"]:hover { background: @acc_hover@; }
QPushButton[primary="true"]:disabled { background: @btn@; color: @muted@; }
QPushButton#play { background: @acc@; color: white; font-size: @px_big@px; font-weight: 800; padding: 12px 26px; }
QPushButton#play:hover { background: @acc_hover@; }
QPushButton#play:disabled { background: @btn@; color: @muted@; }
QPushButton#play[running="true"] { background: @danger@; }
QPushButton#danger { background: transparent; color: @danger@; border: 1px solid @danger@; }
QPushButton#danger:hover { background: @danger@; color: white; }
QPushButton#flat { background: transparent; color: @muted@; padding: 6px 10px; }
QPushButton#flat:hover { color: @text@; background: @hover@; }
QPushButton[nav="true"] { background: transparent; text-align: left; padding: 11px 14px; border-radius: 10px;
                          font-weight: 600; color: @muted@; }
QPushButton[nav="true"]:hover { background: @hover@; color: @text@; }
QPushButton[nav="true"]:checked { background: @acc_soft@; color: @acc@; }
QPushButton[chip="true"] { background: @btn@; border-radius: 15px; padding: 6px 14px; }
QPushButton[chip="true"]:hover { background: @hover@; }
QPushButton[chip="true"]:checked { background: @acc@; color: white; font-weight: 700; }

QTabBar::tab { background: transparent; padding: 9px 16px; margin-right: 4px; border-radius: 10px; color: @muted@;
               font-weight: 600; }
QTabBar::tab:hover { background: @hover@; color: @text@; }
QTabBar::tab:selected { background: @acc_soft@; color: @acc@; }

QGroupBox { border: 1px solid @border@; border-radius: 12px; margin-top: 16px; padding: 18px 14px 12px 14px;
            font-weight: 700; background: @card@; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 8px; color: @text@; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px; border: 1px solid @border@;
                       background: @panel@; }
QCheckBox::indicator:checked { background: @acc@; border-color: @acc@; }

QSlider::groove:horizontal { height: 6px; background: @btn@; border-radius: 3px; }
QSlider::sub-page:horizontal { background: @acc@; border-radius: 3px; }
QSlider::handle:horizontal { background: white; border: 2px solid @acc@; width: 14px; height: 14px;
                             margin: -7px 0; border-radius: 9px; }

QProgressBar { border: none; background: @btn@; border-radius: 3px; max-height: 6px; min-height: 6px;
               text-align: center; color: transparent; }
QProgressBar::chunk { background: @acc@; border-radius: 3px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: @border@; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: @muted@; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: @border@; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QMenu { background: @panel@; border: 1px solid @border@; padding: 6px; border-radius: 10px; }
QMenu::item { padding: 7px 20px; border-radius: 6px; }
QMenu::item:selected { background: @acc@; color: white; }
QMenu::separator { height: 1px; background: @border@; margin: 5px 8px; }
QToolTip { background: @panel@; color: @text@; border: 1px solid @border@; padding: 4px; }
QMessageBox { background: @bg@; }
"""


def build_style(cfg: dict) -> str:
    t = THEMES.get(cfg.get("theme"), THEMES["dark"])
    acc = QColor(cfg.get("accent") or "#2fa36b")
    if not acc.isValid():
        acc = QColor("#2fa36b")
    px = max(11, min(20, int(cfg.get("font_px", 13))))
    vals = {**t, "acc": acc.name(), "acc_hover": acc.lighter(115).name(),
            "acc_soft": f"rgba({acc.red()},{acc.green()},{acc.blue()},45)",
            "px": px, "px_big": px + 4, "h1": px + 12, "h2": px + 4, "small": max(10, px - 2)}
    css = TEMPLATE
    for k, v in vals.items():
        css = css.replace(f"@{k}@", str(v))
    return css


def make_app_icon(size: int = 256) -> QIcon:
    """Иконка приложения: скруглённый квадрат с градиентом и кольцом."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor("#34d399"))
    g.setColorAt(1, QColor("#0f766e"))
    p.setBrush(g)
    p.setPen(Qt.NoPen)
    r = size * 0.22
    p.drawRoundedRect(0, 0, size, size, r, r)
    pen = QPen(QColor("white"), size * 0.11)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    m = size * 0.27
    p.drawEllipse(int(m), int(m), int(size - 2 * m), int(size - 2 * m))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("white"))
    s = size * 0.14
    p.drawRoundedRect(int(size / 2 - s / 2), int(size / 2 - s / 2), int(s), int(s), s * 0.25, s * 0.25)
    p.end()
    return QIcon(pm)


def set_dark_titlebar(widget, cfg: dict) -> None:
    """В Windows красит рамку окна под тему (тёмный режим, а на Windows 11 ещё и цвет заголовка)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        t = THEMES.get(cfg.get("theme"), THEMES["dark"])
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(0 if cfg.get("theme") == "light" else 1)
        for attr in (20, 19):                      # DWMWA_USE_IMMERSIVE_DARK_MODE
            if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), ctypes.sizeof(dark)) == 0:
                break

        def bgr(hexv):
            c = QColor(hexv)
            return ctypes.c_int(c.red() | (c.green() << 8) | (c.blue() << 16))

        for attr, col in ((35, t["side"]), (36, t["text"])):   # цвет заголовка и текста (Windows 11)
            v = bgr(col)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:
        pass


def fade_in(widget, ms: int = 170) -> None:
    """Плавное появление страницы."""
    eff = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(eff)
    anim = QPropertyAnimation(eff, b"opacity", widget)
    anim.setDuration(ms)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    anim.finished.connect(lambda: widget.setGraphicsEffect(None))
    widget._fade = anim
    anim.start()


def letter_pixmap(name: str, size: int = 64) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    hue = sum(map(ord, name)) * 37 % 360
    g.setColorAt(0, QColor.fromHsv(hue, 130, 190))
    g.setColorAt(1, QColor.fromHsv((hue + 30) % 360, 160, 120))
    p.setBrush(g)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(0, 0, size, size, size * 0.22, size * 0.22)
    p.setPen(QColor("white"))
    f = QFont()
    f.setPixelSize(int(size * 0.5))
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, (name[:1] or "?").upper())
    p.end()
    return pm


def human(n: int) -> str:
    for lim, s in ((1_000_000_000, "G"), (1_000_000, "M"), (1_000, "k")):
        if n >= lim:
            return f"{n / lim:.1f}{s}".replace(".0", "")
    return str(n)


def human_size(n: int) -> str:
    return f"{n / 1_048_576:.1f} МБ" if n >= 1_048_576 else f"{max(n // 1024, 1)} КБ"


def play_time(seconds: int) -> str:
    if seconds < 60:
        return "ещё не запускался" if seconds == 0 else "меньше минуты в игре"
    h, m = seconds // 3600, seconds % 3600 // 60
    return f"сыграно {h} ч {m} мин" if h else f"сыграно {m} мин"


def plural(n: int, one: str, few: str, many: str) -> str:
    """1 мод, 2 мода, 5 модов."""
    n10, n100 = n % 10, n % 100
    word = one if n10 == 1 and n100 != 11 else few if 2 <= n10 <= 4 and not 12 <= n100 <= 14 else many
    return f"{n} {word}"
