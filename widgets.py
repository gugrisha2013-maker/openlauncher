"""Повторно используемые виджеты: карточки, сетка, пустые состояния, прогресс, журнал."""
import traceback

from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget)

import core
import theme

# ---------------------------------------------------------------- потоки


STAGES = (("librar", "Скачиваю библиотеки"), ("asset", "Скачиваю ресурсы игры"),
          ("runtime", "Скачиваю Java"), ("java", "Скачиваю Java"),
          ("neoforge", "Устанавливаю NeoForge"), ("forge", "Устанавливаю Forge"),
          ("fabric", "Устанавливаю Fabric"), ("quilt", "Устанавливаю Quilt"),
          ("install", "Устанавливаю"), ("download", "Скачиваю файлы"))


def stage_ru(s: str) -> str:
    low = s.lower()
    for key, ru in STAGES:
        if key in low:
            return ru
    return s


_LIVE: set = set()
_SEEN_FINISHED: set = set()
_reaper = None


def _reap():
    """Отпускает поток только на втором тике после завершения: за это время главный поток успевает принять
    его сигнал «готово». Если удалить объект раньше, PySide отбрасывает ещё не доставленный сигнал,
    и результат операции теряется молча."""
    for th in list(_LIVE):
        if not th.isFinished():
            continue
        if th in _SEEN_FINISHED:
            th.wait()
            _LIVE.discard(th)
            _SEEN_FINISHED.discard(th)
        else:
            _SEEN_FINISHED.add(th)


def keep_thread(th: QThread) -> QThread:
    """QThread нельзя удалять, пока он работает, иначе Qt роняет всю программу («Destroyed while thread is still
    running»). Нельзя и отпускать ссылку в обработчике finished: в этот момент поток ещё считается работающим.
    Поэтому держим ссылку, а освобождает таймер главного потока, когда isFinished() уже истинно."""
    global _reaper
    _LIVE.add(th)
    if _reaper is None:
        _reaper = QTimer()
        _reaper.setInterval(250)
        _reaper.timeout.connect(_reap)
        _reaper.start()
    return th


def shutdown_threads(timeout_ms: int = 3000) -> None:
    """При выходе просим фоновые потоки остановиться и ждём их: иначе Qt роняет процесс на закрытии."""
    for th in list(_LIVE):
        th.requestInterruption()
    for th in list(_LIVE):
        th.wait(timeout_ms)


class Task(QThread):
    """Выполняет fn(task) в фоне. Умеет отменяться: отмена бросается из колбэков загрузки."""
    status = Signal(str)
    progress = Signal(int, int)
    ok = Signal(object)
    fail = Signal(str, str)          # (понятный текст, подробности для лога)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.cancelled = False
        self._max = 0

    def cancel(self):
        self.cancelled = True

    def callbacks(self) -> dict:
        def check():
            if self.cancelled:
                raise core.Cancelled()

        def set_status(s):
            check()
            self.status.emit(str(s))

        def set_progress(v):
            check()
            self.progress.emit(int(v), self._max)

        def set_max(m):
            self._max = int(m)

        return {"setStatus": set_status, "setProgress": set_progress, "setMax": set_max}

    def run(self):
        try:
            self.ok.emit(self.fn(self))
        except core.Cancelled:
            self.fail.emit("Отменено", "cancelled")
        except Exception as e:  # noqa: BLE001
            self.fail.emit(core.friendly_error(e), f"{type(e).__name__}: {e}\n{traceback.format_exc()}")


class LogReader(QThread):
    line = Signal(str)
    ended = Signal(int)

    def __init__(self, proc):
        super().__init__()
        self.proc = proc

    def run(self):
        try:
            for ln in self.proc.stdout:
                self.line.emit(ln.rstrip())
        except Exception as e:  # noqa: BLE001  (битая кодировка и т.п. не должна ронять лаунчер)
            self.line.emit(f"[ошибка чтения лога: {e}]")
        code = self.proc.wait()
        self.line.emit(f"[игра закрыта, код {code}]")
        self.ended.emit(code)


_ICON_CACHE: dict[str, bytes] = {}


class IconFetcher(QThread):
    """Подгружает иконки проектов Modrinth в фоне (с кэшем на время работы)."""
    got = Signal(int, int, bytes)

    def __init__(self, gen, items):
        super().__init__()
        self.gen, self.items = gen, items

    def run(self):
        for key, url in self.items:
            if self.isInterruptionRequested():
                return
            data = _ICON_CACHE.get(url)
            if data is None:
                try:
                    data = core.fetch_bytes(url)
                except Exception:  # noqa: BLE001
                    continue
                _ICON_CACHE[url] = data
            if not self.isInterruptionRequested():
                self.got.emit(self.gen, key, data)


# ---------------------------------------------------------------- базовые элементы


def label(text="", name=None, wrap=False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def button(text, primary=False, name=None, chip=False, nav=False, checkable=False) -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    if primary:
        b.setProperty("primary", True)
    if chip:
        b.setProperty("chip", True)
    if nav:
        b.setProperty("nav", True)
    if name:
        b.setObjectName(name)
    b.setCheckable(checkable)
    return b


def elide(lb: QLabel, text: str, width: int) -> None:
    lb.setText(lb.fontMetrics().elidedText(text, Qt.ElideRight, width))
    lb.setToolTip(text)


def pix(pm: QPixmap, size: int) -> QPixmap:
    return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def instance_pixmap(inst, size: int = 64) -> QPixmap:
    if inst.icon:
        p = inst.dir / inst.icon
        if p.exists():
            pm = QPixmap(str(p))
            if not pm.isNull():
                return pix(pm, size)
    return theme.letter_pixmap(inst.name, size)


class FlowGrid(QWidget):
    """Сетка карточек: число колонок подстраивается под ширину окна."""

    def __init__(self, cell_w=270, spacing=14):
        super().__init__()
        self.cell_w, self.sp = cell_w, spacing
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(spacing)
        self.items: list[QWidget] = []
        self._cols = 0

    def set_widgets(self, widgets):
        for w in self.items:
            self.grid.removeWidget(w)
            w.setParent(None)
            w.deleteLater()
        self.items = list(widgets)
        self._cols = 0
        self._relayout()

    def _cols_for(self, width):
        return max(1, (width + self.sp) // (self.cell_w + self.sp))

    def _relayout(self):
        cols = self._cols_for(self.width())
        if cols == self._cols and self.grid.count() == len(self.items):
            return
        for w in self.items:
            self.grid.removeWidget(w)
        for c in range(max(cols, self._cols) + 1):
            self.grid.setColumnStretch(c, 0)
        self._cols = cols
        for i, w in enumerate(self.items):
            self.grid.addWidget(w, i // cols, i % cols)
            w.show()
        for c in range(cols):
            self.grid.setColumnStretch(c, 1)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()


class EmptyState(QWidget):
    """Пустое состояние: иконка, одна строка объяснения и кнопка действия."""
    clicked = Signal()

    def __init__(self, glyph, title, text="", button_text=None):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(10)
        ic = label(glyph, "emptyIcon")
        ic.setFixedSize(80, 80)
        ic.setAlignment(Qt.AlignCenter)
        lay.addWidget(ic, 0, Qt.AlignHCenter)
        t = label(title, "h2")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        self.text = label(text, "muted", wrap=True)
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setMaximumWidth(460)
        lay.addWidget(self.text, 0, Qt.AlignHCenter)
        self.btn = None
        if button_text:
            self.btn = button(button_text, primary=True)
            self.btn.clicked.connect(self.clicked)
            lay.addWidget(self.btn, 0, Qt.AlignHCenter)

    def set_text(self, text):
        self.text.setText(text)


# ---------------------------------------------------------------- карточки


class InstanceCard(QFrame):
    opened = Signal(object)
    play = Signal(object)
    menu = Signal(object, object)

    def __init__(self, inst, running=False, blocked=False):
        super().__init__()
        self.inst = inst
        self.setObjectName("card")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(158)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(12)
        ic = QLabel()
        ic.setPixmap(instance_pixmap(inst, 56))
        ic.setFixedSize(56, 56)
        top.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(2)
        name = label("", "h2")
        elide(name, inst.name, 170)
        col.addWidget(name)
        col.addWidget(label(f"{inst.mc_version} · {inst.loader}", "muted"))
        top.addLayout(col, 1)
        lay.addLayout(top)
        mods = sum(1 for m in core.list_installed(inst) if m["kind"] == "mod")
        info = [theme.play_time(inst.play_seconds)]
        if mods:
            info.insert(0, theme.plural(mods, "мод", "мода", "модов"))
        lay.addWidget(label(" · ".join(info), "small"))
        lay.addStretch()
        self.btn = button("Стоп" if running else "Играть", primary=True)
        self.btn.setEnabled(running or not blocked)
        self.btn.clicked.connect(self._on_play)
        lay.addWidget(self.btn)

    def _on_play(self):
        self.play.emit(self.inst)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.opened.emit(self.inst)
        super().mousePressEvent(e)

    def contextMenuEvent(self, e):
        self.menu.emit(self.inst, e.globalPos())


class PresetCard(QFrame):
    create = Signal(object)

    def __init__(self, preset):
        super().__init__()
        self.preset = preset
        self.setObjectName("card")
        self.setMinimumHeight(190)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(12)
        ic = QLabel()
        ic.setPixmap(theme.letter_pixmap(preset["name"], 48))
        ic.setFixedSize(48, 48)
        top.addWidget(ic)
        top.addWidget(label(preset["name"], "h2"), 1)
        lay.addLayout(top)
        d = label(preset.get("desc", ""), "muted", wrap=True)
        d.setAlignment(Qt.AlignTop)
        lay.addWidget(d, 1)
        loaders = core.preset_loaders(preset)
        n = max(core.preset_mod_count(preset, ld) for ld in loaders)
        facts = [f"{n} модов" if n else "без модов", " / ".join(loaders),
                 f"~{(preset.get('ram_mb') or 4096) / 1024:g} ГБ"]
        lay.addWidget(label("  ·  ".join(facts), "small"))
        tags = QHBoxLayout()
        tags.setSpacing(6)
        for t in preset.get("tags", [])[:2]:
            tags.addWidget(label(t, "badge"))
        tags.addStretch()
        lay.addLayout(tags)
        b = button("Выбрать и создать", primary=True)
        b.clicked.connect(self._on_create)
        lay.addWidget(b)

    def _on_create(self):
        self.create.emit(self.preset)


class ProjectCard(QFrame):
    """Карточка проекта Modrinth: иконка, название, описание, действие."""
    install = Signal(object)
    versions = Signal(object)

    def __init__(self, hit, kind):
        super().__init__()
        self.hit, self.kind = hit, kind
        self.setObjectName("card")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(14)
        self.icon = QLabel()
        self.icon.setFixedSize(56, 56)
        self.icon.setPixmap(theme.letter_pixmap(hit["title"], 56))
        row.addWidget(self.icon, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(3)
        title = label(hit["title"], "h2")
        col.addWidget(title)
        col.addWidget(label(f"{hit.get('author', '')}  ·  ⬇ {theme.human(hit.get('downloads', 0))}", "small"))
        desc = label(hit.get("description", ""), "muted", wrap=True)
        desc.setMaximumHeight(desc.fontMetrics().lineSpacing() * 2 + 6)
        col.addWidget(desc)
        row.addLayout(col, 1)
        act = QVBoxLayout()
        act.setSpacing(6)
        self.btn = button("Создать инстанс" if kind == "modpack" else "Установить", primary=True)
        self.btn.setMinimumWidth(150)
        self.btn.clicked.connect(self._on_install)
        act.addWidget(self.btn)
        if kind != "modpack":
            v = button("Выбрать версию…", name="flat")
            v.clicked.connect(self._on_versions)
            act.addWidget(v)
        act.addStretch()
        row.addLayout(act)

    def _on_install(self):
        self.install.emit(self)

    def _on_versions(self):
        self.versions.emit(self)

    def set_icon(self, data: bytes):
        try:
            pm = QPixmap()
            if pm.loadFromData(data):
                self.icon.setPixmap(pix(pm, 56))
        except Exception:  # noqa: BLE001  (битая картинка остаётся буквой)
            pass

    def set_state(self, state: str):
        if state == "busy":
            self.btn.setText("Устанавливаю…")
            self.btn.setEnabled(False)
        elif state == "installed":
            self.btn.setText("Установлено ✓")
            self.btn.setEnabled(False)
        else:
            self.btn.setText("Создать инстанс" if self.kind == "modpack" else "Установить")
            self.btn.setEnabled(True)


class ContentRow(QFrame):
    """Строка установленного контента: вкл/выкл, версия, обновление, удаление."""
    toggled = Signal(object)
    removed = Signal(object)
    update = Signal(object)

    def __init__(self, entry, has_update=False):
        super().__init__()
        self.entry = entry
        self.setObjectName("row")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(10)
        self.chk = QCheckBox()
        self.chk.setChecked(entry["enabled"])
        self.chk.setToolTip("Включён" if entry["enabled"] else "Выключен: игра его не загрузит")
        self.chk.toggled.connect(self._on_toggle)
        lay.addWidget(self.chk)
        col = QVBoxLayout()
        col.setSpacing(0)
        title = label("", "h2" if entry["enabled"] else "muted")
        elide(title, entry["title"], 420)
        col.addWidget(title)
        meta = f"v{entry['version']}" if entry["version"] else "из сборки или добавлен вручную"
        col.addWidget(label(meta, "small"))
        lay.addLayout(col, 1)
        lay.addWidget(label(core.KINDS[entry["kind"]][1], "badge"))
        if has_update and entry.get("project_id"):
            lay.addWidget(label("Есть обновление", "warnbadge"))
            b = button("Обновить", primary=True)
            b.clicked.connect(self._on_update)
            lay.addWidget(b)
        rm = button("Удалить", name="danger")
        rm.clicked.connect(self._on_remove)
        lay.addWidget(rm)

    def _on_toggle(self, *_):
        self.toggled.emit(self.entry)

    def _on_update(self):
        self.update.emit(self.entry)

    def _on_remove(self):
        self.removed.emit(self.entry)


# ---------------------------------------------------------------- прогресс и журнал


class ProgressPanel(QFrame):
    """Установка и запуск: этап, прогресс-бар, проценты и кнопка отмены."""
    cancel = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("panelbox")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)
        head = QHBoxLayout()
        self.title = label("", "h2")
        head.addWidget(self.title, 1)
        self.pct = label("", "muted")
        head.addWidget(self.pct)
        self.cancel_btn = button("Отмена", name="danger")
        self.cancel_btn.clicked.connect(self.cancel)
        head.addWidget(self.cancel_btn)
        lay.addLayout(head)
        self.stage = label("", "muted")
        lay.addWidget(self.stage)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        self.hide()

    def begin(self, title):
        self.title.setText(title)
        self.stage.setText("Готовлюсь…")
        self.pct.setText("")
        self.bar.setRange(0, 0)               # бегущая полоска, пока нет цифр
        self.cancel_btn.setEnabled(True)
        self.show()

    def set_stage(self, text):
        self.stage.setText(text)
        self.bar.setRange(0, 0)
        self.pct.setText("")

    def set_progress(self, v, m):
        if m > 0:
            self.bar.setRange(0, m)
            self.bar.setValue(min(v, m))
            self.pct.setText(f"{min(100, v * 100 // m)}%")

    def finish(self):
        self.hide()


class LogDock(QFrame):
    """Свёрнутый по умолчанию журнал. Раскрывается при установке, запуске и ошибках."""

    def __init__(self):
        super().__init__()
        self.setObjectName("dock")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 4, 12, 4)
        lay.setSpacing(4)
        head = QHBoxLayout()
        self.toggle = button("▸ Журнал", name="flat")
        self.toggle.clicked.connect(lambda: self.set_expanded(not self.expanded))
        head.addWidget(self.toggle)
        self.msg = label("", "small")
        self.msg.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.msg, 1)
        self.b_copy = button("Копировать", name="flat")
        self.b_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.view.toPlainText()))
        self.b_clear = button("Очистить", name="flat")
        head.addWidget(self.b_copy)
        head.addWidget(self.b_clear)
        lay.addLayout(head)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumHeight(170)
        self.view.setMinimumHeight(110)
        self.b_clear.clicked.connect(self.view.clear)
        lay.addWidget(self.view)
        self.expanded = True
        self.set_expanded(False)

    def set_expanded(self, on: bool):
        self.expanded = on
        self.view.setVisible(on)
        self.b_copy.setVisible(on)
        self.b_clear.setVisible(on)
        self.toggle.setText("▾ Журнал" if on else "▸ Журнал")

    def expand(self):
        self.set_expanded(True)

    def say(self, text: str):
        self.msg.setText(self.msg.fontMetrics().elidedText(text, Qt.ElideRight, 620))

    def append(self, text: str):
        self.view.appendPlainText(text)
