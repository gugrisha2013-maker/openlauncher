"""Окно лаунчера (PySide6). Запуск: python app.py"""
import re
import sys
import time
from collections import deque

from PySide6.QtCore import QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QIcon, QKeySequence, QPainter, QPixmap,
                           QShortcut)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

import core

THEMES = {
    "dark": dict(bg="#16181d", panel="#1e2128", border="#2c303a", btn="#2a2e38", hover="#343947",
                 text="#e6e8ec", muted="#6b7080", danger="#7a2f33"),
    "amoled": dict(bg="#000000", panel="#0b0b0b", border="#1c1c1c", btn="#141414", hover="#202020",
                   text="#eeeeee", muted="#666666", danger="#7a2f33"),
    "light": dict(bg="#f3f4f6", panel="#ffffff", border="#d3d7de", btn="#e3e6ec", hover="#d6dae2",
                  text="#1b1d22", muted="#8a8f9c", danger="#d9534f"),
}
THEME_NAMES = {"dark": "Тёмная", "amoled": "AMOLED (чёрная)", "light": "Светлая"}
ACCENTS = {"Зелёный": "#2fa36b", "Синий": "#3b82f6", "Фиолетовый": "#8b5cf6",
           "Оранжевый": "#f59e0b", "Красный": "#ef4444", "Розовый": "#ec4899"}

TEMPLATE = """
* { font-size: @px@px; }
QMainWindow, QWidget { background: @bg@; color: @text@; }
QListWidget, QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background: @panel@; border: 1px solid @border@; border-radius: 8px; padding: 6px; color: @text@; }
QListWidget::item { padding: 8px; border-radius: 6px; }
QListWidget::item:selected { background: @acc@; color: white; }
QComboBox QAbstractItemView { background: @panel@; color: @text@; selection-background-color: @acc@; }
QPushButton { background: @btn@; border: none; border-radius: 8px; padding: 8px 14px; color: @text@; }
QPushButton:hover { background: @hover@; }
QPushButton:disabled { color: @muted@; }
QPushButton#play { background: @acc@; color: white; font-size: @px_big@px; font-weight: bold; padding: 14px; }
QPushButton#play:hover { background: @acc_hover@; }
QPushButton#danger { background: @danger@; color: white; }
QTabWidget::pane { border: none; }
QTabBar::tab { background: @panel@; padding: 8px 16px; border-radius: 8px; margin-right: 4px; }
QTabBar::tab:selected { background: @acc@; color: white; }
QProgressBar { border: none; background: @panel@; border-radius: 6px; height: 10px; text-align: center; }
QProgressBar::chunk { background: @acc@; border-radius: 6px; }
QMenu { background: @panel@; border: 1px solid @border@; padding: 4px; }
QMenu::item { padding: 6px 18px; border-radius: 4px; }
QMenu::item:selected { background: @acc@; color: white; }
QToolTip { background: @panel@; color: @text@; border: 1px solid @border@; }
QCheckBox { spacing: 8px; }
"""


def build_style(cfg: dict) -> str:
    t = THEMES.get(cfg.get("theme"), THEMES["dark"])
    acc = QColor(cfg.get("accent") or "#2fa36b")
    if not acc.isValid():
        acc = QColor("#2fa36b")
    px = max(10, min(22, int(cfg.get("font_px", 13))))
    vals = {**t, "acc": acc.name(), "acc_hover": acc.lighter(115).name(), "px": px, "px_big": px + 5}
    css = TEMPLATE
    for k, v in vals.items():
        css = css.replace(f"@{k}@", str(v))
    return css


class Task(QThread):
    """Выполняет fn(task) в фоне, чтобы окно не зависало."""
    status = Signal(str)
    progress = Signal(int, int)
    ok = Signal(object)
    fail = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self._max = 0

    def callbacks(self) -> dict:
        return {"setStatus": lambda s: self.status.emit(str(s)),
                "setProgress": lambda v: self.progress.emit(int(v), self._max),
                "setMax": lambda m: setattr(self, "_max", int(m))}

    def run(self):
        try:
            self.ok.emit(self.fn(self))
        except Exception as e:  # noqa: BLE001
            self.fail.emit(f"{type(e).__name__}: {e}")


class LogReader(QThread):
    line = Signal(str)
    ended = Signal(int)

    def __init__(self, proc):
        super().__init__()
        self.proc = proc

    def run(self):
        for ln in self.proc.stdout:
            self.line.emit(ln.rstrip())
        code = self.proc.wait()
        self.line.emit(f"[игра закрыта, код {code}]")
        self.ended.emit(code)


class IconFetcher(QThread):
    """Подгружает иконки проектов Modrinth в фоне."""
    got = Signal(int, int, bytes)

    def __init__(self, gen, items):
        super().__init__()
        self.gen, self.items = gen, items

    def run(self):
        for row, url in self.items:
            if self.isInterruptionRequested():
                return
            try:
                self.got.emit(self.gen, row, core.fetch_bytes(url))
            except Exception:  # noqa: BLE001
                pass


def make_icon(inst) -> QIcon:
    p = inst.dir / inst.icon if inst.icon else None
    if p and p.exists():
        pm = QPixmap(str(p))
        if not pm.isNull():
            return QIcon(pm)
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    qp = QPainter(pm)
    qp.setRenderHint(QPainter.Antialiasing)
    qp.setBrush(QColor.fromHsv(sum(map(ord, inst.name)) * 37 % 360, 120, 150))
    qp.setPen(Qt.NoPen)
    qp.drawRoundedRect(0, 0, 64, 64, 14, 14)
    qp.setPen(QColor("white"))
    f = QFont()
    f.setPixelSize(34)
    f.setBold(True)
    qp.setFont(f)
    qp.drawText(pm.rect(), Qt.AlignCenter, (inst.name[:1] or "?").upper())
    qp.end()
    return QIcon(pm)


def human(n: int) -> str:
    for lim, s in ((1_000_000_000, "G"), (1_000_000, "M"), (1_000, "k")):
        if n >= lim:
            return f"{n / lim:.1f}{s}".replace(".0", "")
    return str(n)


def human_size(n: int) -> str:
    return f"{n / 1_048_576:.1f} МБ" if n >= 1_048_576 else f"{n // 1024} КБ"


class SettingsDialog(QDialog):
    """Глобальные настройки лаунчера: внешний вид и поведение."""

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки лаунчера")
        self.cfg = dict(cfg)
        self.theme = QComboBox()
        for k, v in THEME_NAMES.items():
            self.theme.addItem(v, k)
        self.theme.setCurrentIndex(max(0, self.theme.findData(cfg.get("theme"))))

        self.accent = QComboBox()
        for name, hexv in ACCENTS.items():
            self.accent.addItem(name, hexv)
        self.accent.addItem("Свой цвет…", "custom")
        cur = cfg.get("accent", "#2fa36b")
        i = self.accent.findData(cur)
        if i < 0:
            self.accent.insertItem(self.accent.count() - 1, f"Свой: {cur}", cur)
            i = self.accent.count() - 2
        self.accent.setCurrentIndex(i)
        self._last_accent = i
        self.accent.activated.connect(self.on_accent)

        self.font_px = QSpinBox()
        self.font_px.setRange(10, 22)
        self.font_px.setSuffix(" px")
        self.font_px.setValue(int(cfg.get("font_px", 13)))
        self.ram = QSpinBox()
        self.ram.setRange(1024, 32768)
        self.ram.setSingleStep(512)
        self.ram.setSuffix(" МБ")
        self.ram.setValue(int(cfg.get("default_ram", 4096)))
        self.jvm = QLineEdit(cfg.get("global_jvm", ""))
        self.jvm.setPlaceholderText("JVM-аргументы для всех инстансов")
        self.launch_action = QComboBox()
        self.launch_action.addItem("Ничего не делать", "nothing")
        self.launch_action.addItem("Сворачивать лаунчер, пока идёт игра", "minimize")
        self.launch_action.setCurrentIndex(max(0, self.launch_action.findData(cfg.get("launch_action"))))
        self.upd = QCheckBox("Проверять обновления модов при открытии инстанса")
        self.upd.setChecked(bool(cfg.get("check_updates_on_open")))
        self.snap = QCheckBox("Показывать снапшоты при создании инстанса")
        self.snap.setChecked(bool(cfg.get("show_snapshots")))
        b_dir = QPushButton("Открыть папку данных лаунчера")
        b_dir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(core.DATA_DIR))))
        b_reset = QPushButton("Сбросить внешний вид")
        b_reset.clicked.connect(self.reset)

        form = QFormLayout(self)
        form.addRow("Тема", self.theme)
        form.addRow("Акцентный цвет", self.accent)
        form.addRow("Размер шрифта", self.font_px)
        form.addRow("Память для новых инстансов", self.ram)
        form.addRow("Общие JVM-аргументы", self.jvm)
        form.addRow("При запуске игры", self.launch_action)
        form.addRow(self.upd)
        form.addRow(self.snap)
        form.addRow(b_dir)
        form.addRow(b_reset)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.setMinimumWidth(460)

    def on_accent(self, idx):
        if self.accent.itemData(idx) != "custom":
            self._last_accent = idx
            return
        col = QColorDialog.getColor(QColor(self.cfg.get("accent", "#2fa36b")), self, "Акцентный цвет")
        if col.isValid():
            self.accent.insertItem(idx, f"Свой: {col.name()}", col.name())
            self.accent.setCurrentIndex(idx)
            self._last_accent = idx
        else:
            self.accent.setCurrentIndex(self._last_accent)

    def reset(self):
        self.theme.setCurrentIndex(0)
        self.accent.setCurrentIndex(0)
        self._last_accent = 0
        self.font_px.setValue(13)

    def values(self) -> dict:
        return {"theme": self.theme.currentData(), "accent": self.accent.currentData(),
                "font_px": self.font_px.value(), "default_ram": self.ram.value(),
                "global_jvm": self.jvm.text().strip(), "launch_action": self.launch_action.currentData(),
                "check_updates_on_open": self.upd.isChecked(), "show_snapshots": self.snap.isChecked()}


class NewInstanceDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Новый инстанс")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Например: Выживание с модами")
        self.version = QComboBox()
        self.snap = QCheckBox("Показывать снапшоты")
        self.snap.setChecked(bool(getattr(parent, "cfg", {}).get("show_snapshots", False)))
        self.loader = QComboBox()
        self.loader.addItems(core.LOADERS)
        self.snap.toggled.connect(self.fill_versions)
        self.fill_versions()

        form = QFormLayout(self)
        form.addRow("Название", self.name)
        form.addRow("Версия игры", self.version)
        form.addRow("", self.snap)
        form.addRow("Загрузчик", self.loader)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.check)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def fill_versions(self):
        self.version.clear()
        try:
            self.version.addItems(core.minecraft_versions(self.snap.isChecked()))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Нет сети?", f"Не удалось получить список версий:\n{e}")

    def check(self):
        mc, ld = self.version.currentText(), self.loader.currentText()
        if not self.name.text().strip():
            return QMessageBox.warning(self, "Название", "Введите название инстанса")
        try:
            if not core.loader_supports(ld, mc):
                return QMessageBox.warning(self, "Версия", f"{ld} не поддерживает {mc}")
        except Exception:
            pass  # нет сети для проверки: проверится при установке
        self.accept()

    def result_instance(self) -> core.Instance:
        return core.Instance(self.name.text().strip(), self.version.currentText(),
                             self.loader.currentText())


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(core.APP_NAME)
        self.resize(1000, 680)
        self.cfg = core.load_config()
        self.instances: list[core.Instance] = []
        self.tasks, self.proc = [], None
        self.tail = deque(maxlen=80)
        self.stopped, self.run_start, self.run_inst = False, 0.0, None
        self.gen, self.icon_thread = 0, None
        self.checked, self.news_loaded = set(), False
        self.setAcceptDrops(True)

        # --- левая панель
        self.lst = QListWidget()
        self.lst.currentRowChanged.connect(self.on_select)
        self.lst.setIconSize(QSize(36, 36))
        self.lst.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lst.customContextMenuRequested.connect(self.inst_menu)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Поиск инстансов (Ctrl+F)")
        self.filter.textChanged.connect(self.apply_filter)
        b_new = QPushButton("＋ Новый инстанс")
        b_new.clicked.connect(self.new_instance)
        b_imp = QPushButton("Импорт пресета")
        b_imp.clicked.connect(self.import_preset)
        b_pack = QPushButton("Импорт сборки (.mrpack)")
        b_pack.clicked.connect(self.import_mrpack_file)
        left = QVBoxLayout()
        left.addWidget(self.filter)
        left.addWidget(self.lst)
        left.addWidget(b_new)
        left.addWidget(b_imp)
        left.addWidget(b_pack)
        b_set = QPushButton("⚙  Настройки лаунчера")
        b_set.clicked.connect(self.open_settings)
        left.addWidget(b_set)
        left_w = QWidget()
        left_w.setLayout(left)
        left_w.setFixedWidth(250)

        # --- вкладки
        self.tabs = QTabWidget()
        self.tabs.addTab(self.build_play(), "Играть")
        self.tabs.addTab(self.build_mods(), "Моды")
        self.tabs.addTab(self.build_worlds(), "Миры")
        self.shots_tab, self.logs_tab, self.news_tab = self.build_shots(), self.build_logs(), self.build_news()
        self.tabs.addTab(self.shots_tab, "Скриншоты")
        self.tabs.addTab(self.logs_tab, "Логи")
        self.tabs.addTab(self.news_tab, "Новости")
        self.tabs.addTab(self.build_settings(), "Настройки")
        self.tabs.currentChanged.connect(self.on_tab)

        # --- низ: прогресс и лог
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.status = QLabel("Готово")
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(130)
        self.log_box.setFont(QFont("Consolas", 9))
        right = QVBoxLayout()
        right.addWidget(self.tabs)
        right.addWidget(self.status)
        right.addWidget(self.bar)
        right.addWidget(self.log_box)
        b_cp = QPushButton("Копировать лог")
        b_cp.clicked.connect(lambda: QApplication.clipboard().setText(self.log_box.toPlainText()))
        b_cl = QPushButton("Очистить")
        b_cl.clicked.connect(self.log_box.clear)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(b_cp)
        row.addWidget(b_cl)
        right.addLayout(row)
        right_w = QWidget()
        right_w.setLayout(right)

        root = QHBoxLayout()
        root.addWidget(left_w)
        root.addWidget(right_w, 1)
        central = QWidget()
        central.setLayout(root)
        self.setCentralWidget(central)
        self.refresh(self.cfg.get("last_instance", ""))
        self.fit_buttons()
        for key, fn in (("Ctrl+N", self.new_instance), ("Ctrl+Return", self.on_play),
                        ("Ctrl+F", self.filter.setFocus), ("Ctrl+,", self.open_settings),
                        ("F5", lambda: self.refresh(self.cur().name if self.cur() else ""))):
            QShortcut(QKeySequence(key), self, activated=fn)

    # ---------- вкладки ----------
    def build_play(self):
        w = QWidget()
        self.title = QLabel("Создайте инстанс слева")
        self.title.setStyleSheet("font-size: 24px; font-weight: bold;")
        self.info = QLabel("")
        self.nick = QLineEdit(self.cfg.get("nick", "Player"))
        self.nick.setPlaceholderText("Ник (3–16 символов: латиница, цифры, _)")
        self.play_btn = QPushButton("ИГРАТЬ")
        self.play_btn.setObjectName("play")
        self.play_btn.clicked.connect(self.on_play)
        lay = QVBoxLayout(w)
        lay.addWidget(self.title)
        lay.addWidget(self.info)
        lay.addStretch()
        lay.addWidget(QLabel("Ник"))
        lay.addWidget(self.nick)
        lay.addWidget(self.play_btn)
        return w

    def build_mods(self):
        w = QWidget()
        self.kind = QComboBox()
        for k, label in (("mod", "Моды"), ("resourcepack", "Ресурспаки"),
                         ("shader", "Шейдеры"), ("modpack", "Сборки")):
            self.kind.addItem(label, k)
        self.kind.currentIndexChanged.connect(self.on_kind)
        self.sort = QComboBox()
        for k, label in (("relevance", "Релевантные"), ("downloads", "Популярные"),
                         ("updated", "Недавно обновлённые"), ("newest", "Новые")):
            self.sort.addItem(label, k)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Поиск на Modrinth…")
        self.q.returnPressed.connect(self.search)
        b_s = QPushButton("Найти")
        b_s.clicked.connect(self.search)
        self.results = QListWidget()
        self.results.setIconSize(QSize(40, 40))
        self.results.setWordWrap(True)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.install_btn = QPushButton("Установить выбранный (с зависимостями)")
        self.install_btn.clicked.connect(self.install_selected)
        b_v = QPushButton("Выбрать версию…")
        b_v.clicked.connect(self.pick_version)
        self.mods_list = QListWidget()
        self.mods_list.setWordWrap(True)
        self.mods_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        b_u = QPushButton("Проверить обновления")
        b_u.clicked.connect(self.check_updates)
        b_t = QPushButton("Включить / выключить выбранный")
        b_t.clicked.connect(self.toggle_selected)
        b_r = QPushButton("Удалить выбранный")
        b_r.setObjectName("danger")
        b_r.clicked.connect(self.remove_selected)
        top = QHBoxLayout()
        top.addWidget(self.kind)
        top.addWidget(self.q, 1)
        top.addWidget(self.sort)
        top.addWidget(b_s)
        cols = QHBoxLayout()
        l = QVBoxLayout()
        l.addWidget(QLabel("Результаты"))
        l.addWidget(self.results)
        l.addWidget(self.install_btn)
        l.addWidget(b_v)
        r = QVBoxLayout()
        r.addWidget(QLabel("Установлено в инстансе"))
        r.addWidget(self.mods_list)
        r.addWidget(b_u)
        r.addWidget(b_t)
        r.addWidget(b_r)
        cols.addLayout(l, 3)
        cols.addLayout(r, 2)
        lay = QVBoxLayout(w)
        lay.addLayout(top)
        lay.addLayout(cols)
        return w

    def build_shots(self):
        w = QWidget()
        self.shots = QListWidget()
        self.shots.setViewMode(QListWidget.IconMode)
        self.shots.setIconSize(QSize(200, 112))
        self.shots.setResizeMode(QListWidget.Adjust)
        self.shots.setMovement(QListWidget.Static)
        self.shots.setSpacing(6)
        self.shots.itemDoubleClicked.connect(
            lambda i: QDesktopServices.openUrl(QUrl.fromLocalFile(i.data(Qt.UserRole))))
        b_f = QPushButton("Открыть папку скриншотов")
        b_f.clicked.connect(self.open_shots_folder)
        b_d = QPushButton("Удалить выбранный")
        b_d.setObjectName("danger")
        b_d.clicked.connect(self.delete_shot)
        row = QHBoxLayout()
        row.addWidget(QLabel("Двойной клик открывает скриншот"))
        row.addStretch()
        row.addWidget(b_f)
        row.addWidget(b_d)
        lay = QVBoxLayout(w)
        lay.addWidget(self.shots)
        lay.addLayout(row)
        return w

    def build_logs(self):
        w = QWidget()
        self.log_files = QComboBox()
        self.log_files.currentIndexChanged.connect(self.load_log_file)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(QFont("Consolas", 9))
        b_r = QPushButton("Обновить")
        b_r.clicked.connect(self.refresh_logs)
        b_c = QPushButton("Копировать")
        b_c.clicked.connect(lambda: QApplication.clipboard().setText(self.log_view.toPlainText()))
        top = QHBoxLayout()
        top.addWidget(self.log_files, 1)
        top.addWidget(b_r)
        top.addWidget(b_c)
        lay = QVBoxLayout(w)
        lay.addLayout(top)
        lay.addWidget(self.log_view)
        return w

    def build_news(self):
        w = QWidget()
        self.news = QListWidget()
        self.news.setWordWrap(True)
        self.news.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.news.itemDoubleClicked.connect(lambda i: QDesktopServices.openUrl(QUrl(i.data(Qt.UserRole))))
        b = QPushButton("Обновить новости")
        b.clicked.connect(self.load_news)
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Новости Minecraft (двойной клик открывает статью)"))
        lay.addWidget(self.news)
        lay.addWidget(b)
        return w

    def on_tab(self, *_):
        w = self.tabs.currentWidget()
        if w is self.shots_tab:
            self.refresh_shots()
        elif w is self.logs_tab:
            self.refresh_logs()
        elif w is self.news_tab and not self.news_loaded:
            self.load_news()

    def refresh_shots(self):
        self.shots.clear()
        it = self.cur()
        for p in (core.list_screenshots(it) if it else []):
            pm = QPixmap(str(p))
            if pm.isNull():
                continue
            pm = pm.scaled(200, 112, Qt.KeepAspectRatio, Qt.FastTransformation)
            item = QListWidgetItem(QIcon(pm), p.stem[:16])
            item.setData(Qt.UserRole, str(p))
            self.shots.addItem(item)

    def open_shots_folder(self):
        it = self.cur()
        if it:
            (it.dir / "screenshots").mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(it.dir / "screenshots")))

    def delete_shot(self):
        sel = self.shots.currentItem()
        if sel and QMessageBox.question(self, "Удалить", "Удалить скриншот?") == QMessageBox.Yes:
            from pathlib import Path
            Path(sel.data(Qt.UserRole)).unlink(missing_ok=True)
            self.refresh_shots()

    def refresh_logs(self):
        it = self.cur()
        self.log_files.blockSignals(True)
        self.log_files.clear()
        for p in (core.list_logs(it) if it else []):
            self.log_files.addItem(p.name if p.parent.name == "logs" else f"краш: {p.name}", str(p))
        self.log_files.blockSignals(False)
        self.load_log_file()

    def load_log_file(self, *_):
        path = self.log_files.currentData()
        if not path:
            return self.log_view.setPlainText("Логов пока нет: запустите игру.")
        from pathlib import Path
        self.log_view.setPlainText(core.read_tail(Path(path)))
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def load_news(self):
        self.status.setText("Загружаю новости…")

        def done(items):
            self.news_loaded = True
            self.status.setText("Новости загружены")
            self.news.clear()
            for n in items:
                item = QListWidgetItem(f"{n['title']}\n{n['date']} · {n['category']}\n{n['text'][:160]}")
                item.setData(Qt.UserRole, n["link"])
                self.news.addItem(item)

        self.run_task(lambda t: core.get_news(), done, silent=True)

    # ---------- список инстансов: фильтр, меню, перетаскивание, настройки ----------
    def apply_filter(self, *_):
        q = self.filter.text().strip().lower()
        for i in range(self.lst.count()):
            self.lst.item(i).setHidden(q not in self.instances[i].name.lower())

    def inst_menu(self, pos):
        item = self.lst.itemAt(pos)
        if not item:
            return
        self.lst.setCurrentItem(item)
        m = QMenu(self)
        for label, fn in (("Играть", self.on_play), ("Переименовать…", self.rename_instance),
                          ("Сделать копию", self.duplicate_instance), ("Открыть папку", self.open_folder),
                          ("Удалить", self.delete_instance)):
            m.addAction(label, fn)
        m.exec(self.lst.mapToGlobal(pos))

    def rename_instance(self):
        it = self.cur()
        if not it:
            return
        name, ok = QInputDialog.getText(self, "Переименовать", "Новое название:", text=it.name)
        if ok and name.strip():
            try:
                core.rename_instance(it, name)
            except OSError as e:
                return self.on_fail(str(e))
            self.cfg["last_instance"] = it.name
            core.save_config(self.cfg)
            self.refresh(it.name)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if p.lower().endswith(".mrpack"):
                self.import_mrpack_file(p)
            elif p.lower().endswith(".json"):
                self.import_preset(p)

    def open_settings(self):
        d = SettingsDialog(self.cfg, self)
        if d.exec():
            self.cfg.update(d.values())
            core.save_config(self.cfg)
            self.apply_theme()
            self.status.setText("Настройки лаунчера сохранены")

    def apply_theme(self):
        QApplication.instance().setStyleSheet(build_style(self.cfg))
        for wd in self.findChildren(QWidget):       # пересчитать размеры под новый шрифт
            wd.updateGeometry()
        self.fit_buttons()
        self.centralWidget().layout().invalidate()
        self.centralWidget().layout().activate()

    def fit_buttons(self):
        """Кнопки не должны обрезать текст при любом размере шрифта."""
        for b in self.findChildren(QPushButton):
            b.ensurePolished()
            b.setMinimumWidth(b.fontMetrics().horizontalAdvance(b.text()) + 44)

    def build_worlds(self):
        w = QWidget()
        self.worlds = QListWidget()
        self.backups = QListWidget()
        b_bk = QPushButton("Сделать бэкап сейчас")
        b_bk.clicked.connect(self.backup_now)
        b_op = QPushButton("Открыть папку сохранений")
        b_op.clicked.connect(self.open_saves)
        b_rs = QPushButton("Восстановить из выбранного бэкапа")
        b_rs.setObjectName("danger")
        b_rs.clicked.connect(self.restore_selected)
        cols = QHBoxLayout()
        l = QVBoxLayout()
        l.addWidget(QLabel("Миры"))
        l.addWidget(self.worlds)
        l.addWidget(b_op)
        r = QVBoxLayout()
        r.addWidget(QLabel("Бэкапы (перед массовым обновлением модов делаются сами)"))
        r.addWidget(self.backups)
        r.addWidget(b_bk)
        r.addWidget(b_rs)
        cols.addLayout(l)
        cols.addLayout(r)
        lay = QVBoxLayout(w)
        lay.addLayout(cols)
        return w

    def build_settings(self):
        w = QWidget()
        self.ram = QSpinBox()
        self.ram.setRange(1024, 32768)
        self.ram.setSingleStep(512)
        self.ram.setSuffix(" МБ")
        self.jvm = QLineEdit()
        self.jvm.setPlaceholderText("Доп. JVM-аргументы, например -XX:+UseG1GC")
        self.java = QLineEdit()
        self.java.setPlaceholderText("Путь к java (пусто = лаунчер подберёт сам)")
        self.win_w, self.win_h = QSpinBox(), QSpinBox()
        for s in (self.win_w, self.win_h):
            s.setRange(0, 7680)
            s.setSpecialValueText("по умолчанию")
        self.server = QLineEdit()
        self.server.setPlaceholderText("host[:port] — сразу заходить на сервер (пусто = в меню)")
        b_save = QPushButton("Сохранить")
        b_save.clicked.connect(self.save_settings)
        b_exp = QPushButton("Экспорт пресета…")
        b_exp.clicked.connect(self.export_preset)
        b_ico = QPushButton("Сменить иконку…")
        b_ico.clicked.connect(self.change_icon)
        b_mr = QPushButton("Экспорт сборкой .mrpack…")
        b_mr.clicked.connect(self.export_mrpack_file)
        b_dup = QPushButton("Сделать копию инстанса")
        b_dup.clicked.connect(self.duplicate_instance)
        b_open = QPushButton("Открыть папку инстанса")
        b_open.clicked.connect(self.open_folder)
        b_del = QPushButton("Удалить инстанс")
        b_del.setObjectName("danger")
        b_del.clicked.connect(self.delete_instance)
        form = QFormLayout()
        form.addRow("Память", self.ram)
        form.addRow("JVM-аргументы", self.jvm)
        form.addRow("Java", self.java)
        form.addRow("Ширина окна", self.win_w)
        form.addRow("Высота окна", self.win_h)
        form.addRow("Сервер", self.server)
        lay = QVBoxLayout(w)
        lay.addLayout(form)
        for b in (b_save, b_exp, b_mr, b_ico, b_dup, b_open, b_del):
            lay.addWidget(b)
        lay.addStretch()
        return w

    # ---------- состояние ----------
    def cur(self):
        i = self.lst.currentRow()
        return self.instances[i] if 0 <= i < len(self.instances) else None

    def refresh(self, select: str = ""):
        self.instances = core.list_instances()
        self.lst.blockSignals(True)
        self.lst.clear()
        for it in self.instances:
            self.lst.addItem(QListWidgetItem(make_icon(it), f"{it.name}\n{it.mc_version} · {it.loader}"))
        self.lst.blockSignals(False)
        self.apply_filter()
        idx = next((i for i, it in enumerate(self.instances) if it.name == select), 0)
        if self.instances:
            self.lst.setCurrentRow(idx)
        self.on_select()

    def on_select(self, *_):
        it = self.cur()
        has = it is not None
        self.play_btn.setEnabled(has)
        if not has:
            self.title.setText("Создайте инстанс слева")
            self.info.setText("")
            self.mods_list.clear()
            self.worlds.clear()
            self.backups.clear()
            return
        self.title.setText(it.name)
        state = "готов к запуску" if it.installed else "будет скачан при первом запуске"
        if it.play_seconds >= 60:
            state += f" · сыграно {it.play_seconds // 3600} ч {it.play_seconds % 3600 // 60} мин"
        self.info.setText(f"Minecraft {it.mc_version} · {it.loader} · {sum(x['kind'] == 'mod' for x in core.list_installed(it))} модов · {state}")
        self.ram.setValue(it.ram_mb)
        self.jvm.setText(it.jvm_args)
        self.java.setText(it.java_path)
        self.win_w.setValue(it.width)
        self.win_h.setValue(it.height)
        self.server.setText(it.server)
        self.mods_list.clear()
        for m in core.list_installed(it):
            extra = f"  ({m['version']})" if m["version"] else "  · из сборки/вручную"
            off = "" if m["enabled"] else "[ВЫКЛ] "
            item = QListWidgetItem(f"{off}[{core.KINDS[m['kind']][1]}] {m['title']}{extra}")
            item.setData(Qt.UserRole, m)
            self.mods_list.addItem(item)
        self.refresh_worlds()
        self.on_tab()
        if self.cfg.get("check_updates_on_open") and it.mods and it.name not in self.checked:
            self.checked.add(it.name)
            self.run_task(lambda t: core.check_updates(it),
                          lambda found: self.status.setText(
                              f"Есть обновления модов: {len(found)} (вкладка «Моды» → «Проверить обновления»)")
                          if found else None, silent=True)

    def log(self, text: str):
        self.log_box.appendPlainText(text)

    def run_task(self, fn, on_ok=None, silent=False):
        t = Task(fn)
        t.status.connect(lambda s: (self.status.setText(s), self.log(s)))
        t.progress.connect(lambda v, m: (self.bar.setMaximum(max(m, 1)), self.bar.setValue(v)))
        t.ok.connect(lambda r: (self.bar.setValue(0), on_ok(r) if on_ok else None))
        t.fail.connect(self.log if silent else self.on_fail)
        t.finished.connect(lambda: self.tasks.remove(t))
        self.tasks.append(t)
        t.start()
        return t

    def on_fail(self, msg):
        self.status.setText("Ошибка")
        self.log(msg)
        QMessageBox.critical(self, "Ошибка", msg)

    # ---------- действия ----------
    def new_instance(self):
        d = NewInstanceDialog(self)
        if d.exec():
            inst = d.result_instance()
            inst.name = core.unique_name(inst.name)  # иначе save() затёр бы старый инстанс
            inst.ram_mb = int(self.cfg.get("default_ram", 4096))
            inst.save()
            self.refresh(inst.name)

    def set_running(self, on: bool):
        self.play_btn.setText("СТОП" if on else "ИГРАТЬ")

    def on_play(self):
        if self.proc and self.proc.poll() is None:
            self.stopped = True
            self.proc.terminate()
            return
        it = self.cur()
        nick = self.nick.text().strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", nick):
            return QMessageBox.warning(self, "Ник", "Ник: 3–16 символов, латиница, цифры и _")
        self.cfg.update(nick=nick, last_instance=it.name)
        core.save_config(self.cfg)
        if it.installed:
            return self.start_game(it, nick)
        self.play_btn.setEnabled(False)

        def job(t):
            core.install_instance(it, t.callbacks())

        def done(_):
            self.play_btn.setEnabled(True)
            self.on_select()
            self.start_game(it, nick)

        # при ошибке установки кнопка иначе осталась бы выключенной навсегда
        self.run_task(job, done).fail.connect(lambda _: self.play_btn.setEnabled(True))

    def start_game(self, it, nick):
        self.status.setText(f"Запускаю {it.name}…")
        try:
            proc = core.launch(it, nick)
        except Exception as e:  # noqa: BLE001
            return self.on_fail(str(e))
        self.proc = proc
        self.set_running(True)
        self.stopped, self.run_start, self.run_inst = False, time.time(), it
        self.tail.clear()
        self.reader = LogReader(proc)
        self.reader.line.connect(self.on_game_line)
        self.reader.ended.connect(self.on_game_end)
        self.reader.start()
        if self.cfg.get("launch_action") == "minimize":
            self.showMinimized()

    def on_game_line(self, ln):
        self.tail.append(ln)
        self.log(ln)

    def on_game_end(self, code):
        self.set_running(False)
        if self.cfg.get("launch_action") == "minimize":
            self.showNormal()
            self.activateWindow()
        it = self.run_inst
        if it:
            it.play_seconds += int(time.time() - self.run_start)
            it.last_played = time.time()
            it.save()
            self.refresh(it.name)
        if code != 0 and not self.stopped:
            text = "\n".join(self.tail)
            hints = core.diagnose(text)
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("Игра закрылась с ошибкой")
            box.setText((hints or "Причину по логу определить не удалось.")
                        + f"\n\nКод выхода: {code}. Последние строки лога — по кнопке «Подробнее».")
            box.setDetailedText(text)
            box.exec()

    def on_kind(self, *_):
        is_pack = self.kind.currentData() == "modpack"
        self.install_btn.setText("Создать инстанс из сборки" if is_pack
                                 else "Установить выбранный (с зависимостями)")
        self.results.clear()

    def search(self):
        it, kind, q, sort = self.cur(), self.kind.currentData(), self.q.text(), self.sort.currentData()
        if not it and kind != "modpack":
            return
        self.status.setText("Ищу…")
        self.run_task(lambda t: [{**h, "_kind": kind} for h in core.search_projects(q, it, kind, sort=sort)],
                      self.show_results)

    def show_results(self, hits):
        self.status.setText(f"Найдено: {len(hits)}")
        self.results.clear()
        for h in hits:
            item = QListWidgetItem(f"{h['title']}  ·  {h.get('author', '')}  ·  ⬇ {human(h.get('downloads', 0))}"
                                   f"\n{h['description'][:110]}")
            item.setData(Qt.UserRole, (h["project_id"], h["title"], h["_kind"]))
            self.results.addItem(item)
        self.gen += 1
        if self.icon_thread:
            self.icon_thread.requestInterruption()
        todo = [(i, h["icon_url"]) for i, h in enumerate(hits) if h.get("icon_url")]
        self.icon_thread = IconFetcher(self.gen, todo)
        self.icon_thread.got.connect(self.on_icon)
        self.icon_thread.start()

    def on_icon(self, gen, row, data):
        pm = QPixmap()
        if gen == self.gen and pm.loadFromData(data) and row < self.results.count():
            self.results.item(row).setIcon(QIcon(pm))

    def after_install(self, names):
        msg = ("Установлено: " + ", ".join(names)) if names else "Уже актуально"
        self.status.setText(msg)
        self.log(msg)
        self.on_select()

    def pick_version(self):
        it, sel = self.cur(), self.results.currentItem()
        if not it or not sel:
            return
        pid, title, kind = sel.data(Qt.UserRole)
        if kind == "modpack":
            return QMessageBox.information(self, "Сборка", "У сборок версию выбирать не нужно: берётся последняя.")
        self.status.setText("Загружаю список версий…")

        def got(vers):
            self.status.setText("Готово")
            if not vers:
                return QMessageBox.information(self, "Версии", "Подходящих версий нет")
            labels = [f"{v['version_number']} · {v['version_type']} · {v['date_published'][:10]}" for v in vers]
            label, ok = QInputDialog.getItem(self, title, "Версия:", labels, 0, False)
            if ok:
                v = vers[labels.index(label)]
                self.run_task(lambda t: core.install_mod(it, pid, title, kind, version_id=v["id"]),
                              self.after_install)

        self.run_task(lambda t: core.list_versions(pid, it, kind), got)

    # ---------- миры, иконка, экспорт ----------
    def refresh_worlds(self):
        it = self.cur()
        self.worlds.clear()
        self.backups.clear()
        if not it:
            return
        for wd in core.list_worlds(it):
            when = time.strftime("%d.%m.%Y %H:%M", time.localtime(wd["mtime"]))
            self.worlds.addItem(f"{wd['name']}  ·  {human_size(wd['size'])}  ·  {when}")
        for p in core.list_backups(it):
            item = QListWidgetItem(f"{p.stem[6:]}  ·  {human_size(p.stat().st_size)}")
            item.setData(Qt.UserRole, str(p))
            self.backups.addItem(item)

    def backup_now(self):
        it = self.cur()
        if it:
            self.run_task(lambda t: core.backup_worlds(it), lambda p: (
                self.refresh_worlds(), self.status.setText("Бэкап готов" if p else "Миров пока нет")))

    def restore_selected(self):
        it, sel = self.cur(), self.backups.currentItem()
        if it and sel and QMessageBox.question(
                self, "Восстановление", "Текущие миры будут заменены бэкапом (с них тоже сделается копия). Продолжить?") \
                == QMessageBox.Yes:
            self.run_task(lambda t: core.restore_backup(it, sel.data(Qt.UserRole)), lambda _: (
                self.refresh_worlds(), self.status.setText("Миры восстановлены")))

    def open_saves(self):
        it = self.cur()
        if it:
            (it.dir / "saves").mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(it.dir / "saves")))

    def change_icon(self):
        it = self.cur()
        if not it:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Иконка", "", "Изображения (*.png *.jpg *.jpeg *.webp)")
        if path:
            core.set_icon(it, path)
            self.refresh(it.name)

    def export_mrpack_file(self):
        it = self.cur()
        if not it:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт сборки", f"{it.name}.mrpack", "Сборка (*.mrpack)")
        if path:
            self.run_task(lambda t: core.export_mrpack(it, path),
                          lambda _: self.status.setText("Сборка сохранена"))

    def install_selected(self):
        sel = self.results.currentItem()
        if not sel:
            return
        pid, title, kind = sel.data(Qt.UserRole)
        self.status.setText(f"Ставлю {title}…")
        if kind == "modpack":
            return self.run_task(lambda t: core.install_modpack(pid, title, t.callbacks()),
                                 lambda inst: (self.refresh(inst.name),
                                               self.status.setText(f"Сборка «{inst.name}» готова")))
        it = self.cur()
        if not it:
            return

        def done(names):
            msg = ("Установлено: " + ", ".join(names)) if names else "Уже актуально"
            self.status.setText(msg)
            self.log(msg)
            self.on_select()

        self.run_task(lambda t: core.install_mod(it, pid, title, kind), done)

    def remove_selected(self):
        it, sel = self.cur(), self.mods_list.currentItem()
        if it and sel:
            d = sel.data(Qt.UserRole)
            core.remove_entry(it, d["kind"], d["filename"])
            self.on_select()

    def toggle_selected(self):
        it, sel = self.cur(), self.mods_list.currentItem()
        if it and sel:
            d = sel.data(Qt.UserRole)
            core.toggle_entry(it, d["kind"], d["filename"])
            row = self.mods_list.currentRow()
            self.on_select()
            self.mods_list.setCurrentRow(row)

    def check_updates(self):
        it = self.cur()
        if not it:
            return
        self.status.setText("Проверяю обновления…")

        def done(found):
            if not found:
                return self.status.setText("Всё актуально")
            names = "\n".join(m["title"] for m in found)
            if QMessageBox.question(self, "Обновления", f"Есть обновления:\n{names}\n\nОбновить?") \
                    != QMessageBox.Yes:
                return self.status.setText("Обновление отменено")
            self.run_task(lambda t: core.update_all(it, found),
                          lambda _: (self.on_select(), self.status.setText("Обновлено")))

        self.run_task(lambda t: core.check_updates(it), done)

    def duplicate_instance(self):
        it = self.cur()
        if not it:
            return
        name, ok = QInputDialog.getText(self, "Копия", "Название копии:", text=f"{it.name} (копия)")
        if ok and name.strip():
            self.run_task(lambda t: core.duplicate_instance(it, name.strip()),
                          lambda n: self.refresh(n.name))

    def import_mrpack_file(self, path=None):
        if not isinstance(path, str):
            path, _ = QFileDialog.getOpenFileName(self, "Сборка Modrinth", "", "Сборка (*.mrpack)")
        if path:
            self.run_task(lambda t: core.import_mrpack(path, callback=t.callbacks()),
                          lambda inst: (self.refresh(inst.name),
                                        self.status.setText(f"Сборка «{inst.name}» готова")))

    def save_settings(self):
        it = self.cur()
        if it:
            it.ram_mb, it.jvm_args = self.ram.value(), self.jvm.text()
            it.java_path, it.server = self.java.text().strip(), self.server.text().strip()
            it.width, it.height = self.win_w.value(), self.win_h.value()
            it.save()
            self.status.setText("Настройки сохранены")

    def export_preset(self):
        it = self.cur()
        if not it:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт пресета", f"{it.name}.json", "JSON (*.json)")
        if path:
            core.export_preset(it, path)
            self.status.setText("Пресет сохранён")

    def import_preset(self, path=None):
        if not isinstance(path, str):
            path, _ = QFileDialog.getOpenFileName(self, "Импорт пресета", "", "JSON (*.json)")
        if not path:
            return
        try:
            inst, mods = core.import_preset(path)
        except Exception as e:  # noqa: BLE001
            return self.on_fail(str(e))
        self.refresh(inst.name)

        def job(t):
            core.install_instance(inst, t.callbacks())
            failed = []
            for m in mods:
                t.status.emit(f"Мод: {m['title']}")
                try:
                    core.install_mod(inst, m["project_id"], m["title"], m.get("kind", "mod"))
                except Exception:  # noqa: BLE001
                    failed.append(m["title"])
            return failed

        def done(failed):
            self.on_select()
            if failed:
                QMessageBox.information(self, "Часть модов не поставилась", "\n".join(failed))

        self.run_task(job, done)

    def open_folder(self):
        it = self.cur()
        if it:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(it.dir)))

    def delete_instance(self):
        it = self.cur()
        if it and QMessageBox.question(self, "Удалить", f"Удалить «{it.name}» вместе с модами и мирами?") \
                == QMessageBox.Yes:
            core.delete_instance(it)
            self.refresh()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyleSheet(build_style(core.load_config()))
    w = Main()
    w.show()
    sys.exit(app.exec())
