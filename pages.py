"""Страницы лаунчера: главная, страница инстанса, каталог."""
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QScrollArea, QSlider, QSpinBox, QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

import core
import theme
from dialogs import UpdatePlanDialog
from widgets import (ContentRow, EmptyState, FlowGrid, IconFetcher, InstanceCard, PresetCard,
                     ProjectCard, button, elide, instance_pixmap, keep_thread, label)


def scroll(widget: QWidget) -> QScrollArea:
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setFrameShape(QFrame.NoFrame)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    s.setWidget(widget)
    return s


def vbox(margins=(0, 0, 0, 0), spacing=10) -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return w, lay


# ====================================================================== главная


class HomePage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.presets = core.load_presets()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)
        self.stack.addWidget(self._onboarding())
        self.stack.addWidget(self._library())

    # --- первый запуск
    def _onboarding(self):
        body, v = vbox((36, 32, 36, 32), 12)
        v.addWidget(label("Добро пожаловать в OpenLauncher", "h1"))
        v.addWidget(label("Выберите, с чего начать. Игра, Java и моды скачаются сами: вам останется нажать «Играть».",
                          "muted", wrap=True))
        v.addSpacing(8)
        v.addWidget(label("Ваш ник в игре", "h2"))
        edit, err = QLineEdit(), label("", "error")
        edit.setMaximumWidth(340)
        self.main.bind_nick(edit, err)
        v.addWidget(edit)
        v.addWidget(err)
        v.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(10)
        b1 = button("＋ Свой инстанс")
        b1.clicked.connect(self.main.new_instance)
        b2 = button("Импорт сборки .mrpack")
        b2.clicked.connect(lambda: self.main.import_mrpack())
        b3 = button("Популярные сборки")
        b3.clicked.connect(lambda: self.main.open_catalog(None, "modpack"))
        b4 = button("Импорт из другого лаунчера")
        b4.clicked.connect(self.main.import_other_launcher)
        for b in (b1, b2, b4, b3):
            row.addWidget(b)
        row.addStretch()
        v.addLayout(row)
        v.addSpacing(6)
        v.addWidget(label("Или возьмите готовый пресет: создаётся в один клик", "h2"))
        self.onb_presets = FlowGrid(255)
        v.addWidget(self.onb_presets)
        v.addStretch()
        return scroll(body)

    # --- когда инстансы уже есть
    def _library(self):
        body, v = vbox((32, 26, 32, 26), 14)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(label("Инстансы", "h1"), 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск (Ctrl+F)")
        self.search.setMaximumWidth(220)
        self.search.textChanged.connect(lambda *_: self.refresh())
        head.addWidget(self.search)
        b_new = button("＋ Создать", primary=True)
        b_new.clicked.connect(self.main.new_instance)
        b_pack = button("Импорт .mrpack")
        b_pack.clicked.connect(lambda: self.main.import_mrpack())
        b_json = button("Импорт пресета")
        b_json.clicked.connect(lambda: self.main.import_preset())
        b_imp = button("Импорт из лаунчера")
        b_imp.clicked.connect(self.main.import_other_launcher)
        self.sort_inst = QComboBox()
        for key, text in (("recent", "Недавние"), ("name", "По названию"), ("playtime", "По времени игры")):
            self.sort_inst.addItem(text, key)
        self.sort_inst.currentIndexChanged.connect(lambda *_: self.refresh())
        head.addWidget(self.sort_inst)
        for b in (b_new, b_pack, b_imp, b_json):
            head.addWidget(b)
        v.addLayout(head)
        self.grid = FlowGrid(270)
        v.addWidget(self.grid)
        self.no_match = label("Ничего не найдено по такому запросу.", "muted")
        v.addWidget(self.no_match)
        v.addSpacing(10)
        import datetime as _dt
        v.addWidget(label(core.TIPS[_dt.date.today().toordinal() % len(core.TIPS)], "muted", wrap=True))
        v.addWidget(label("Готовые пресеты", "h2"))
        self.lib_presets = FlowGrid(255)
        v.addWidget(self.lib_presets)
        v.addStretch()
        return scroll(body)

    def _preset_cards(self):
        out = []
        for p in self.presets:
            c = PresetCard(p)
            c.create.connect(self.main.create_from_preset)
            out.append(c)
        return out

    def focus_search(self):
        if self.stack.currentIndex() == 1:
            self.search.setFocus()

    def refresh(self):
        m = self.main
        self.stack.setCurrentIndex(1 if m.instances else 0)
        q = self.search.text().strip().lower()
        cards = []
        items = list(m.instances)
        mode = self.sort_inst.currentData() if hasattr(self, "sort_inst") else "recent"
        if mode == "name":
            items.sort(key=lambda i: (not i.pinned, i.name.lower()))
        elif mode == "playtime":
            items.sort(key=lambda i: (not i.pinned, -i.play_seconds))
        for it in items:
            if q and q not in it.name.lower():
                continue
            running = m.is_running(it)
            c = InstanceCard(it, running=running, blocked=m.game_running() and not running)
            c.opened.connect(m.open_instance)
            c.play.connect(m.play)
            c.menu.connect(m.instance_menu)
            cards.append(c)
        self.grid.set_widgets(cards)
        self.no_match.setVisible(bool(m.instances) and not cards)
        self.onb_presets.set_widgets(self._preset_cards())
        self.lib_presets.set_widgets(self._preset_cards())


# ====================================================================== инстанс


class InstancePage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.inst = None
        self.updates: set[str] = set()
        self.update_plan: dict = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 18, 28, 8)
        lay.setSpacing(10)
        back = button("‹  Все инстансы", name="flat")
        back.clicked.connect(main.go_home)
        lay.addWidget(back, 0, Qt.AlignLeft)

        head = QHBoxLayout()
        head.setSpacing(14)
        self.icon = QLabel()
        self.icon.setFixedSize(64, 64)
        head.addWidget(self.icon)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = label("", "h1")
        self.meta = label("", "muted", wrap=True)
        col.addWidget(self.title)
        col.addWidget(self.meta)
        head.addLayout(col, 1)
        self.play_btn = button("ИГРАТЬ", name="play")
        self.play_btn.setMinimumWidth(200)
        self.play_btn.clicked.connect(lambda: main.play(self.inst))
        head.addWidget(self.play_btn)
        lay.addLayout(head)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_content(), "Контент")
        self.tabs.addTab(self._build_worlds(), "Миры")
        self.tabs.addTab(self._build_shots(), "Скриншоты")
        self.tabs.addTab(self._build_logs(), "Логи")
        self.tabs.addTab(self._build_settings(), "Настройки")
        self.tabs.currentChanged.connect(lambda *_: self.refresh_tab())
        lay.addWidget(self.tabs, 1)

    # ---------------------------------------------------------------- шапка
    def set_instance(self, inst):
        if not self.inst or self.inst.name != inst.name:
            self.updates = set()
            self.update_plan = {}
        self.inst = inst
        self.update_header()
        self.fill_settings()
        self.refresh_tab()
        if self.main.cfg.get("check_updates_on_open") and inst.mods and inst.name not in self.main.checked:
            self.main.checked.add(inst.name)
            self.check_updates(silent=True)

    def update_header(self):
        it = self.inst
        if not it:
            return
        self.icon.setPixmap(instance_pixmap(it, 64))
        elide(self.title, it.name, 560)
        state = "готов к запуску" if it.installed else "скачается при первом запуске"
        self.meta.setText(f"Minecraft {it.mc_version} · {it.loader} · {theme.play_time(it.play_seconds)} · {state}")
        self.update_play()

    def update_play(self):
        if not self.inst:
            return
        m = self.main
        running = m.is_running(self.inst)
        self.play_btn.setText("СТОП" if running else "ИГРАТЬ")
        self.play_btn.setProperty("running", running)
        self.play_btn.setEnabled(running or not m.game_running())
        self.play_btn.style().unpolish(self.play_btn)
        self.play_btn.style().polish(self.play_btn)

    def refresh_tab(self):
        if not self.inst:
            return
        i = self.tabs.currentIndex()
        (self.refresh_content, self.refresh_worlds, self.refresh_shots, self.refresh_logs,
         lambda: None)[i]()

    # ---------------------------------------------------------------- контент
    def _build_content(self):
        w, v = vbox((0, 12, 0, 0), 10)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        b_add = button("＋ Добавить контент", primary=True)
        b_add.clicked.connect(lambda: self.main.open_catalog(self.inst))
        self.b_check = button("Проверить обновления")
        self.b_check.clicked.connect(lambda: self.check_updates())
        self.b_all = button("Обновить всё", primary=True)
        self.b_all.clicked.connect(self.update_all)
        self.b_all.hide()
        bar.addWidget(b_add)
        bar.addWidget(self.b_check)
        bar.addWidget(self.b_all)
        bar.addStretch()
        self.count = label("", "muted")
        bar.addWidget(self.count)
        v.addLayout(bar)
        self.c_stack = QStackedWidget()
        empty = EmptyState("↓", "Здесь пока пусто",
                           "Добавьте моды, ресурспаки или шейдеры из каталога. Зависимости подтянутся сами.",
                           "Открыть каталог")
        empty.clicked.connect(lambda: self.main.open_catalog(self.inst))
        self.rows_holder, self.rows = vbox((0, 0, 6, 0), 8)
        self.rows.addStretch()
        self.c_stack.addWidget(empty)
        self.c_stack.addWidget(scroll(self.rows_holder))
        v.addWidget(self.c_stack, 1)
        return w

    def refresh_content(self):
        it = self.inst
        entries = core.list_installed(it)
        while self.rows.count() > 1:
            item = self.rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for e in entries:
            row = ContentRow(e, has_update=e.get("project_id") in self.updates)
            row.toggled.connect(self.on_toggle)
            row.removed.connect(self.on_remove)
            row.update.connect(self.on_update)
            self.rows.insertWidget(self.rows.count() - 1, row)
        self.c_stack.setCurrentIndex(1 if entries else 0)
        self.count.setText(f"{len(entries)} шт.")
        self.b_all.setVisible(bool(self.updates))
        self.b_check.setEnabled(any(e.get("project_id") for e in entries))

    def on_toggle(self, e):
        core.toggle_entry(self.inst, e["kind"], e["filename"])
        self.refresh_content()

    def on_remove(self, e):
        if self.main.confirm("Удалить?", f"Удалить «{e['title']}» из инстанса?", "Удалить"):
            core.remove_entry(self.inst, e["kind"], e["filename"])
            self.refresh_content()
            self.main.refresh_home()

    def on_update(self, e):
        item = self.update_plan.get(e["project_id"])
        if item:
            self.main.apply_updates(self.inst, [item], self._after_update)

    def check_updates(self, silent=False):
        it = self.inst

        def done(plan):
            self.update_plan = {x["entry"]["project_id"]: x for x in plan}
            self.updates = set(self.update_plan)
            self.refresh_content()
            self.main.toast(f"Есть обновления: {len(plan)}" if plan else "Всё актуально")

        self.main.run_task(lambda t: core.plan_updates(it), done, silent=silent)

    def update_all(self):
        """Показывает, что именно обновится, и ставит только выбранное."""
        if not self.update_plan:
            return self.check_updates()
        d = UpdatePlanDialog(list(self.update_plan.values()), self)
        if d.exec():
            chosen = d.selected()
            if chosen:
                self.main.apply_updates(self.inst, chosen, self._after_update)

    def _after_update(self, report):
        for title, _, _ in report["updated"]:
            for pid, x in list(self.update_plan.items()):
                if x["entry"]["title"] == title:
                    self.update_plan.pop(pid)
        self.updates = set(self.update_plan)
        self.refresh_content()

    # ---------------------------------------------------------------- миры
    def _build_worlds(self):
        w, v = vbox((0, 12, 0, 0), 10)
        self.w_stack = QStackedWidget()
        self.w_stack.addWidget(EmptyState(
            "○", "Миров пока нет",
            "Запустите игру и создайте мир: он появится здесь, и лаунчер сможет делать его бэкапы."))
        body, bl = vbox((0, 0, 0, 0), 10)
        cols = QHBoxLayout()
        cols.setSpacing(14)
        left, lv = vbox((0, 0, 0, 0), 8)
        lv.addWidget(label("Миры", "h2"))
        self.worlds = QListWidget()
        lv.addWidget(self.worlds, 1)
        b_open = button("Открыть папку сохранений")
        b_open.clicked.connect(lambda: self.main.open_sub(self.inst, "saves"))
        lv.addWidget(b_open)
        right, rv = vbox((0, 0, 0, 0), 8)
        rv.addWidget(label("Бэкапы", "h2"))
        rv.addWidget(label("Перед массовым обновлением модов бэкап делается сам.", "small"))
        self.backups = QListWidget()
        rv.addWidget(self.backups, 1)
        self.b_bk = button("Сделать бэкап сейчас")
        self.b_bk.clicked.connect(self.backup_now)
        b_rs = button("Восстановить из выбранного", name="danger")
        b_rs.clicked.connect(self.restore_selected)
        rv.addWidget(self.b_bk)
        rv.addWidget(b_rs)
        cols.addWidget(left, 1)
        cols.addWidget(right, 1)
        bl.addLayout(cols)
        self.w_stack.addWidget(body)
        v.addWidget(self.w_stack, 1)
        return w

    def refresh_worlds(self):
        it = self.inst
        worlds, backups = core.list_worlds(it), core.list_backups(it)
        self.worlds.clear()
        self.backups.clear()
        for wd in worlds:
            when = time.strftime("%d.%m.%Y %H:%M", time.localtime(wd["mtime"]))
            self.worlds.addItem(f"{wd['name']}   ·   {theme.human_size(wd['size'])}   ·   {when}")
        for p in backups:
            item = QListWidgetItem(f"{p.stem[6:]}   ·   {theme.human_size(p.stat().st_size)}")
            item.setData(Qt.UserRole, str(p))
            self.backups.addItem(item)
        self.b_bk.setEnabled(bool(worlds))
        self.w_stack.setCurrentIndex(1 if worlds or backups else 0)

    def backup_now(self):
        it = self.inst
        self.main.run_task(lambda t: core.backup_worlds(it), lambda p: (
            self.refresh_worlds(), self.main.toast("Бэкап готов" if p else "Миров пока нет")))

    def restore_selected(self):
        it, sel = self.inst, self.backups.currentItem()
        if not sel:
            return self.main.toast("Выберите бэкап в списке")
        if self.main.confirm("Восстановление",
                             "Текущие миры будут заменены бэкапом (с них тоже сделается копия). Продолжить?",
                             "Восстановить"):
            self.main.run_task(lambda t: core.restore_backup(it, sel.data(Qt.UserRole)), lambda _: (
                self.refresh_worlds(), self.main.toast("Миры восстановлены")))

    # ---------------------------------------------------------------- скриншоты
    def _build_shots(self):
        w, v = vbox((0, 12, 0, 0), 10)
        self.s_stack = QStackedWidget()
        empty = EmptyState("▣", "Скриншотов пока нет", "Нажмите F2 в игре: снимки появятся здесь.",
                           "Открыть папку скриншотов")
        empty.clicked.connect(lambda: self.main.open_sub(self.inst, "screenshots"))
        body, bl = vbox((0, 0, 0, 0), 10)
        self.shots = QListWidget()
        self.shots.setViewMode(QListWidget.IconMode)
        self.shots.setIconSize(QSize(200, 112))
        self.shots.setResizeMode(QListWidget.Adjust)
        self.shots.setMovement(QListWidget.Static)
        self.shots.setSpacing(8)
        self.shots.itemDoubleClicked.connect(
            lambda i: QDesktopServices.openUrl(QUrl.fromLocalFile(i.data(Qt.UserRole))))
        bl.addWidget(self.shots, 1)
        row = QHBoxLayout()
        row.addWidget(label("Двойной клик открывает снимок", "small"))
        row.addStretch()
        b_f = button("Открыть папку")
        b_f.clicked.connect(lambda: self.main.open_sub(self.inst, "screenshots"))
        b_d = button("Удалить выбранный", name="danger")
        b_d.clicked.connect(self.delete_shot)
        row.addWidget(b_f)
        row.addWidget(b_d)
        bl.addLayout(row)
        self.s_stack.addWidget(empty)
        self.s_stack.addWidget(body)
        v.addWidget(self.s_stack, 1)
        return w

    def refresh_shots(self):
        self.shots.clear()
        for p in core.list_screenshots(self.inst):
            pm = QPixmap(str(p))
            if pm.isNull():
                continue
            pm = pm.scaled(200, 112, Qt.KeepAspectRatio, Qt.FastTransformation)
            item = QListWidgetItem(QIcon(pm), p.stem[:16])
            item.setData(Qt.UserRole, str(p))
            self.shots.addItem(item)
        self.s_stack.setCurrentIndex(1 if self.shots.count() else 0)

    def delete_shot(self):
        sel = self.shots.currentItem()
        if sel and self.main.confirm("Удалить", "Удалить этот скриншот?", "Удалить"):
            Path(sel.data(Qt.UserRole)).unlink(missing_ok=True)
            self.refresh_shots()

    # ---------------------------------------------------------------- логи
    def _build_logs(self):
        w, v = vbox((0, 12, 0, 0), 10)
        self.l_stack = QStackedWidget()
        self.l_stack.addWidget(EmptyState("≡", "Логов пока нет", "Они появятся после первого запуска игры."))
        body, bl = vbox((0, 0, 0, 0), 8)
        top = QHBoxLayout()
        self.log_files = QComboBox()
        self.log_files.currentIndexChanged.connect(self.load_log)
        top.addWidget(self.log_files, 1)
        b_r = button("Обновить")
        b_r.clicked.connect(self.refresh_logs)
        b_c = button("Копировать")
        b_c.clicked.connect(lambda: self.main.copy_text(self.log_view.toPlainText()))
        top.addWidget(b_r)
        top.addWidget(b_c)
        bl.addLayout(top)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        bl.addWidget(self.log_view, 1)
        self.l_stack.addWidget(body)
        v.addWidget(self.l_stack, 1)
        return w

    def refresh_logs(self):
        self.log_files.blockSignals(True)
        self.log_files.clear()
        for p in core.list_logs(self.inst):
            self.log_files.addItem(p.name if p.parent.name == "logs" else f"краш: {p.name}", str(p))
        self.log_files.blockSignals(False)
        self.l_stack.setCurrentIndex(1 if self.log_files.count() else 0)
        self.load_log()

    def load_log(self, *_):
        path = self.log_files.currentData()
        if path:
            self.log_view.setPlainText(core.read_tail(Path(path)))
            sb = self.log_view.verticalScrollBar()
            sb.setValue(sb.maximum())

    # ---------------------------------------------------------------- настройки инстанса
    def _build_settings(self):
        outer, ov = vbox((0, 12, 0, 0), 8)
        body, v = vbox((0, 0, 8, 0), 6)

        g = QGroupBox("Версия игры")
        gl = QHBoxLayout(g)
        self.ver_label = label("", "muted")
        gl.addWidget(self.ver_label, 1)
        b_ver = button("Сменить версию…")
        b_ver.clicked.connect(lambda: self.main.change_version(self.inst))
        gl.addWidget(b_ver)
        v.addWidget(g)

        g = QGroupBox("Игра")
        gl = QVBoxLayout(g)
        row = QHBoxLayout()
        self.ram_slider = QSlider(Qt.Horizontal)
        self.ram_slider.setRange(1024, max(core.max_game_ram_mb(), 2048))
        self.ram_slider.setSingleStep(512)
        self.ram_slider.setPageStep(512)
        self.ram_spin = QSpinBox()
        self.ram_spin.setRange(1024, max(core.max_game_ram_mb(), 2048))
        self.ram_spin.setSingleStep(512)
        self.ram_spin.setSuffix(" МБ")
        self.ram_slider.valueChanged.connect(self._ram_changed)
        self.ram_spin.valueChanged.connect(self._ram_changed)
        row.addWidget(label("Память", "muted"))
        row.addWidget(self.ram_slider, 1)
        row.addWidget(self.ram_spin)
        gl.addLayout(row)
        self.ram_hint = label("", "small", wrap=True)
        gl.addWidget(self.ram_hint)
        v.addWidget(g)

        g = QGroupBox("Java")
        gl = QVBoxLayout(g)
        self.java_auto = QCheckBox("Подобрать Java автоматически (рекомендуется)")
        self.java_auto.toggled.connect(lambda on: (self.java_path.setEnabled(not on), self.java_browse.setEnabled(not on)))
        gl.addWidget(self.java_auto)
        jr = QHBoxLayout()
        self.java_path = QLineEdit()
        self.java_path.setPlaceholderText("Путь к java / javaw.exe")
        self.java_browse = button("Выбрать…")
        self.java_browse.clicked.connect(self._pick_java)
        jr.addWidget(self.java_path, 1)
        jr.addWidget(self.java_browse)
        gl.addLayout(jr)
        self.jvm = QLineEdit()
        self.jvm.setPlaceholderText("Доп. JVM-аргументы, например -XX:+UseG1GC")
        gl.addWidget(label("JVM-аргументы", "small"))
        gl.addWidget(self.jvm)
        v.addWidget(g)

        g = QGroupBox("Окно")
        gl = QHBoxLayout(g)
        self.win_w, self.win_h = QSpinBox(), QSpinBox()
        for s in (self.win_w, self.win_h):
            s.setRange(0, 7680)
            s.setSpecialValueText("авто")
        gl.addWidget(label("Ширина", "muted"))
        gl.addWidget(self.win_w)
        gl.addWidget(label("Высота", "muted"))
        gl.addWidget(self.win_h)
        gl.addStretch()
        v.addWidget(g)

        g = QGroupBox("Сервер")
        gl = QVBoxLayout(g)
        self.server = QLineEdit()
        self.server.setPlaceholderText("host[:port]: заходить сразу на сервер (пусто = в главное меню)")
        gl.addWidget(self.server)
        v.addWidget(g)

        g = QGroupBox("Инстанс")
        gl = QGridLayout(g)
        gl.setSpacing(8)
        m = self.main
        for n, (text, fn) in enumerate((("Переименовать", lambda: m.rename_instance(self.inst)),
                         ("Сменить иконку", lambda: m.change_icon(self.inst)),
                         ("Сделать копию", lambda: m.duplicate_instance(self.inst)),
                         ("Экспорт пресета", lambda: m.export_preset(self.inst)),
                         ("Экспорт .mrpack", lambda: m.export_mrpack(self.inst)),
                         ("Открыть папку", lambda: m.open_sub(self.inst, "")))):
            b = button(text)
            b.clicked.connect(fn)
            gl.addWidget(b, n // 3, n % 3)
        v.addWidget(g)

        g = QGroupBox("Опасная зона")
        gl = QHBoxLayout(g)
        gl.addWidget(label("Удаление стирает моды, миры и скриншоты этого инстанса навсегда.", "muted", wrap=True), 1)
        b_del = button("Удалить инстанс…", name="danger")
        b_del.clicked.connect(lambda: m.delete_instance(self.inst))
        gl.addWidget(b_del)
        v.addWidget(g)
        v.addStretch()

        ov.addWidget(scroll(body), 1)
        bar = QHBoxLayout()
        bar.addStretch()
        b_save = button("Сохранить изменения", primary=True)
        b_save.clicked.connect(self.save_settings)
        bar.addWidget(b_save)
        ov.addLayout(bar)
        return outer

    def _ram_changed(self, value):
        value = max(1024, round(value / 512) * 512)
        for w in (self.ram_slider, self.ram_spin):
            if w.value() != value:
                w.blockSignals(True)
                w.setValue(value)
                w.blockSignals(False)
        it = self.inst
        mods = sum(1 for e in core.list_installed(it) if e["kind"] == "mod") if it else 0
        rec = core.recommended_ram(it.loader if it else "Vanilla", mods)
        total = core.total_ram_mb()
        text = (f"Рекомендуем {rec / 1024:g} ГБ: ваниль около 2 ГБ, с модами 4–6 ГБ, большие сборки по их описанию. "
                f"Всего памяти на компьютере: {total / 1024:.0f} ГБ.")
        if value > core.max_game_ram_mb():
            text = "Слишком много: системе не останется памяти. " + text
            self.ram_hint.setObjectName("error")
        elif value < rec:
            text = f"Мало: с таким объёмом возможны вылеты. " + text
            self.ram_hint.setObjectName("error")
        else:
            self.ram_hint.setObjectName("small")
        self.ram_hint.style().unpolish(self.ram_hint)
        self.ram_hint.style().polish(self.ram_hint)
        self.ram_hint.setText(text)

    def _pick_java(self):
        path, _ = QFileDialog.getOpenFileName(self, "Java", "", "Java (java javaw.exe java.exe);;Все файлы (*)")
        if path:
            self.java_path.setText(path)

    def fill_settings(self):
        it = self.inst
        if not it:
            return
        self.ver_label.setText(f"Сейчас: Minecraft {it.mc_version}, {it.loader}. Моды подберутся под новую версию.")
        self._ram_changed(min(it.ram_mb, self.ram_spin.maximum()))
        self.java_auto.setChecked(not it.java_path)
        self.java_path.setText(it.java_path)
        self.java_path.setEnabled(bool(it.java_path))
        self.java_browse.setEnabled(bool(it.java_path))
        self.jvm.setText(it.jvm_args)
        self.win_w.setValue(it.width)
        self.win_h.setValue(it.height)
        self.server.setText(it.server)

    def save_settings(self):
        it = self.inst
        it.ram_mb = self.ram_spin.value()
        it.java_path = "" if self.java_auto.isChecked() else self.java_path.text().strip()
        it.jvm_args = self.jvm.text().strip()
        it.width, it.height = self.win_w.value(), self.win_h.value()
        it.server = self.server.text().strip()
        it.save()
        self.main.toast("Настройки инстанса сохранены")


# ====================================================================== каталог


class CatalogPage(QWidget):
    KINDS = (("mod", "Моды"), ("resourcepack", "Ресурспаки"), ("shader", "Шейдеры"), ("modpack", "Сборки"))
    PAGE = 30

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.kind, self.category = "mod", None
        self.offset, self.gen, self.icon_gen = 0, 0, 0
        self.cache: dict = {}
        self.cards: list[ProjectCard] = []
        self.icon_thread = None
        self.sort_touched = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 8)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.addWidget(label("Каталог", "h1"), 1)
        head.addWidget(label("Устанавливать в", "muted"))
        self.target = QComboBox()
        self.target.setMinimumWidth(260)
        self.target.currentIndexChanged.connect(lambda *_: self._target_changed())
        head.addWidget(self.target)
        lay.addLayout(head)

        kinds = QHBoxLayout()
        kinds.setSpacing(8)
        self.kind_group = QButtonGroup(self)
        self.kind_btns = {}
        for k, text in self.KINDS:
            b = button(text, chip=True, checkable=True)
            b.clicked.connect(lambda _=False, key=k: self.set_kind(key))
            self.kind_group.addButton(b)
            self.kind_btns[k] = b
            kinds.addWidget(b)
        kinds.addStretch()
        lay.addLayout(kinds)
        self.kind_btns["mod"].setChecked(True)

        sr = QHBoxLayout()
        sr.setSpacing(8)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Поиск на Modrinth: пусто = популярное")
        self.q.returnPressed.connect(self.reload)
        self.sort = QComboBox()
        for k, text in core.SORTS:
            self.sort.addItem(text, k)
        self.sort.activated.connect(lambda *_: (setattr(self, "sort_touched", True), self.reload()))
        b_go = button("Найти", primary=True)
        b_go.clicked.connect(self.reload)
        sr.addWidget(self.q, 1)
        sr.addWidget(self.sort)
        sr.addWidget(b_go)
        lay.addLayout(sr)

        self.cat_grid = FlowGrid(150, 8)
        lay.addWidget(self.cat_grid)

        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.hide()
        lay.addWidget(self.busy)

        self.stack = QStackedWidget()
        self.res_holder, self.res = vbox((0, 0, 6, 0), 10)
        self.more_btn = button("Показать ещё")
        self.more_btn.clicked.connect(self.more)
        self.res.addWidget(self.more_btn, 0, Qt.AlignHCenter)
        self.res.addStretch()
        self.stack.addWidget(scroll(self.res_holder))
        self.msg_holder, self.msg_lay = vbox()
        self.stack.addWidget(self.msg_holder)
        lay.addWidget(self.stack, 1)
        self._build_categories()

    # ---- цель установки и категории
    def refresh_targets(self):
        keep = self.current_inst().name if self.current_inst() else None
        self.target.blockSignals(True)
        self.target.clear()
        for it in self.main.instances:
            self.target.addItem(QIcon(instance_pixmap(it, 24)), f"{it.name}  ·  {it.mc_version} {it.loader}", it)
        idx = next((i for i in range(self.target.count()) if self.target.itemData(i).name == keep), 0)
        if self.target.count():
            self.target.setCurrentIndex(idx)
        self.target.blockSignals(False)

    def current_inst(self):
        return self.target.currentData()

    def _target_changed(self):
        self.reload()

    def set_kind(self, kind):
        self.kind, self.category = kind, None
        self.kind_btns[kind].setChecked(True)
        self._build_categories()
        self.reload()

    def _build_categories(self):
        grp = QButtonGroup(self.cat_grid)
        chips = []
        for key, text in [(None, "Все")] + core.CATEGORIES[self.kind]:
            b = button(text, chip=True, checkable=True)
            b.setChecked(key == self.category)
            b.clicked.connect(lambda _=False, k=key: self._set_category(k))
            grp.addButton(b)
            chips.append(b)
        self.cat_grid.set_widgets(chips)

    def _set_category(self, key):
        self.category = key
        self.reload()

    def open(self, inst=None, kind=None):
        self.refresh_targets()
        if inst is not None:
            for i in range(self.target.count()):
                if self.target.itemData(i).name == inst.name:
                    self.target.blockSignals(True)
                    self.target.setCurrentIndex(i)
                    self.target.blockSignals(False)
        if kind and kind != self.kind:
            self.kind, self.category = kind, None
            self.kind_btns[kind].setChecked(True)
            self._build_categories()
        self.reload()

    # ---- загрузка результатов
    def _clear_cards(self):
        for c in self.cards:
            if c is not None:
                self.res.removeWidget(c)
                c.deleteLater()
        self.cards = []

    def _show_message(self, glyph, title, text, btn=None, cb=None):
        while self.msg_lay.count():
            it = self.msg_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        es = EmptyState(glyph, title, text, btn)
        if cb and btn:
            es.clicked.connect(cb)
        self.msg_lay.addWidget(es)
        self.stack.setCurrentIndex(1)
        self.busy.hide()

    def reload(self, *_, reset=True):
        inst = self.current_inst()
        kind, category = self.kind, self.category
        if kind != "modpack" and inst is None:
            self._clear_cards()
            return self._show_message("+", "Сначала создайте инстанс",
                                      "Каталог подбирает моды под версию игры и загрузчик вашего инстанса.",
                                      "Создать инстанс", self.main.new_instance)
        if reset:
            self.offset = 0
            self._clear_cards()
            self.icon_gen += 1
            if self.icon_thread:                      # старые иконки больше не нужны, но поток живёт до конца
                self.icon_thread.requestInterruption()
        q = self.q.text().strip()
        sort = self.sort.currentData()
        if q and not self.sort_touched:
            sort = "relevance"
        target = inst if kind != "modpack" else None
        offset = self.offset
        key = (kind, category, sort, q, target.mc_version if target else "", target.loader if target else "", offset)
        self.gen += 1
        gen = self.gen
        if key in self.cache:
            return self._show_hits(self.cache[key], gen, reset)
        self.busy.show()
        self.more_btn.hide()

        def job(t):
            return core.search_projects(q, target, kind, self.PAGE, sort, category, offset)

        self.main.run_task(job, lambda hits: self._loaded(key, gen, hits, reset), silent=True,
                           on_fail=lambda msg: gen == self.gen and self._show_message(
                               "!", "Не удалось загрузить каталог", msg, "Повторить", self.reload))

    def _loaded(self, key, gen, hits, reset):
        self.cache[key] = hits
        if gen == self.gen:
            try:
                self._show_hits(hits, gen, reset)
            except Exception as e:  # noqa: BLE001  (не роняем каталог из-за одной странной карточки)
                self.main.log(f"Каталог: не удалось показать результаты: {type(e).__name__}: {e}")
                self._show_message("!", "Не удалось показать результаты", core.friendly_error(e),
                                   "Повторить", self.reload)

    def _show_hits(self, hits, gen, reset):
        self.busy.hide()
        if reset and not hits:
            return self._show_message("?", "Ничего не найдено",
                                      "Попробуйте другой запрос или категорию. Каталог показывает только то, "
                                      "что подходит под версию и загрузчик выбранного инстанса.")
        self.stack.setCurrentIndex(0)
        inst = self.current_inst()
        installed = {m["project_id"] for m in inst.mods} if inst else set()
        start = len(self.cards)
        for h in hits:
            try:
                card = ProjectCard(h, self.kind)
                card.install.connect(self.on_install)
                card.versions.connect(self.on_versions)
                if h["project_id"] in installed:
                    card.set_state("installed")
                self.res.insertWidget(self.res.count() - 2, card)
            except Exception as e:  # noqa: BLE001  (одна странная карточка не должна ломать страницу)
                self.main.log(f"Каталог: пропущена карточка «{h.get('title', '?')}»: {type(e).__name__}: {e}")
                self.cards.append(None)               # место сохраняем, чтобы индексы иконок не съехали
                continue
            self.cards.append(card)
        self.more_btn.setVisible(len(hits) >= self.PAGE)
        todo = [(start + i, h["icon_url"]) for i, h in enumerate(hits) if h.get("icon_url")]
        if todo:
            self.icon_thread = keep_thread(IconFetcher(self.icon_gen, todo))
            self.icon_thread.got.connect(self._on_icon)
            self.icon_thread.start()

    def _on_icon(self, gen, idx, data):
        if gen == self.icon_gen and idx < len(self.cards) and self.cards[idx] is not None:
            self.cards[idx].set_icon(data)

    def more(self):
        self.offset += self.PAGE
        self.reload(reset=False)

    # ---- действия
    def on_install(self, card):
        pid, title = card.hit["project_id"], card.hit["title"]
        if self.kind == "modpack":
            return self.main.install_modpack(pid, title)
        inst, kind = self.current_inst(), self.kind
        card.set_state("busy")

        def done(names):
            card.set_state("installed")
            self.main.toast("Установлено: " + ", ".join(names) if names else "Уже стоит последняя версия")
            self.main.after_content_change(inst)

        self.main.run_task(lambda t: core.install_mod(inst, pid, title, kind), done, silent=True,
                           on_fail=lambda msg: (card.set_state("ready"), self.main.show_error(msg)))

    def on_versions(self, card):
        inst, kind = self.current_inst(), self.kind
        pid, title = card.hit["project_id"], card.hit["title"]

        def got(vers):
            if not vers:
                return self.main.toast("Подходящих версий нет")
            labels = [f"{v['version_number']} · {v['version_type']} · {v['date_published'][:10]}" for v in vers]
            lab, ok = QInputDialog.getItem(self, title, "Версия:", labels, 0, False)
            if ok:
                v = vers[labels.index(lab)]
                card.set_state("busy")
                self.main.run_task(
                    lambda t: core.install_mod(inst, pid, title, kind, version_id=v["id"]),
                    lambda names: (card.set_state("installed"), self.main.toast("Установлено: " + ", ".join(names)
                                                                                 if names else "Эта версия уже стоит"),
                                   self.main.after_content_change(inst)),
                    silent=True, on_fail=lambda msg: (card.set_state("ready"), self.main.show_error(msg)))

        self.main.run_task(lambda t: core.list_versions(pid, inst, kind), got)
