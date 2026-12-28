"""Диалоги: создание инстанса и настройки лаунчера (тема, поведение)."""
from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout)

import core
import theme
from widgets import Task, keep_thread


PICK_V, PICK_L = "— выберите версию —", "— выберите загрузчик —"


class NewInstanceDialog(QDialog):
    """Версия и загрузчик выбираются явно: пока не выбраны, «Создать» не сработает."""

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Новый инстанс")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Например: Выживание с друзьями")
        self.version = QComboBox()
        self.snap = QCheckBox("Показывать снапшоты")
        self.snap.setChecked(bool(cfg.get("show_snapshots")))
        self.loader = QComboBox()
        self.loader.addItem(PICK_L)
        self.loader.addItems(core.LOADERS)
        self.hint = QLabel("")
        self.hint.setObjectName("small")
        self.hint.setWordWrap(True)
        self.snap.toggled.connect(self.fill_versions)
        self.loader.currentIndexChanged.connect(self.update_hint)
        self.latest = ""
        self.fill_versions()
        self.update_hint()
        b_last = QPushButton("Взять последнюю релизную")
        b_last.clicked.connect(self.pick_latest)

        form = QFormLayout(self)
        form.setSpacing(12)
        form.addRow("Название", self.name)
        form.addRow("Версия игры", self.version)
        form.addRow("", b_last)
        form.addRow("", self.snap)
        form.addRow("Загрузчик", self.loader)
        form.addRow("", self.hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Создать")
        bb.button(QDialogButtonBox.Cancel).setText("Отмена")
        bb.accepted.connect(self.check)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.setMinimumWidth(460)

    def update_hint(self, *_):
        self.hint.setText({
            "Vanilla": "Чистая игра без модов.",
            "Fabric": "Лёгкий загрузчик: большинство современных модов и оптимизации (Sodium, Lithium).",
            "Quilt": "Совместим с модами Fabric, плюс свои.",
            "Forge": "Классический загрузчик, много старых модов.",
            "NeoForge": "Современный наследник Forge для новых версий игры.",
        }.get(self.loader.currentText(), "Загрузчик определяет, какие моды можно ставить. Без модов выбирайте Vanilla."))

    def fill_versions(self):
        self.version.clear()
        self.version.addItem(PICK_V)
        try:
            versions = core.minecraft_versions(self.snap.isChecked())
            self.version.addItems(versions)
            self.latest = next(iter(core.minecraft_versions(False)), "")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Нет сети?", f"Не удалось получить список версий:\n{core.friendly_error(e)}")

    def pick_latest(self):
        i = self.version.findText(self.latest)
        if i >= 0:
            self.version.setCurrentIndex(i)

    def check(self):
        mc, ld = self.version.currentText(), self.loader.currentText()
        if not self.name.text().strip():
            return QMessageBox.warning(self, "Название", "Введите название инстанса")
        if mc == PICK_V:
            return QMessageBox.warning(self, "Версия", "Выберите версию игры (или нажмите «Взять последнюю релизную»).")
        if ld == PICK_L:
            return QMessageBox.warning(self, "Загрузчик", "Выберите загрузчик. Для игры без модов это Vanilla.")
        try:
            if not core.loader_supports(ld, mc):
                return QMessageBox.warning(self, "Версия", f"{ld} не поддерживает {mc}. Выберите другую версию.")
        except Exception:  # noqa: BLE001
            pass  # нет сети для проверки: проверится при установке
        self.accept()

    def result_instance(self) -> core.Instance:
        ld = self.loader.currentText()
        return core.Instance(core.unique_name(self.name.text().strip()), self.version.currentText(), ld,
                             ram_mb=core.recommended_ram(ld))


class PresetDialog(QDialog):
    """Перед созданием по пресету: версия, загрузчик, название, память и предпросмотр того, что реально поставится."""

    def __init__(self, preset, cfg, parent=None):
        super().__init__(parent)
        self.preset = preset
        self.setWindowTitle(f"Пресет «{preset['name']}»")
        self.cov = None                     # покрытие проектов API: {slug: {...}}
        self.check = None                   # результат check_preset для текущего выбора
        self._tok = 0
        self.name = QLineEdit(core.unique_name(preset["name"]))
        self.loader = QComboBox()
        self.loader.addItems(core.preset_loaders(preset))
        self.version = QComboBox()
        self.version.setEditable(False)
        self.ram = QSpinBox()
        self.ram.setRange(1024, max(core.max_game_ram_mb(), 2048))
        self.ram.setSingleStep(512)
        self.ram.setSuffix(" МБ")
        self.ram.setValue(min(preset.get("ram_mb") or 4096, self.ram.maximum()))
        self.info = QLabel(preset.get("desc", ""))
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        self.status = QLabel("Подбираю версию и проверяю моды в каталоге…")
        self.status.setWordWrap(True)
        self.missing = QLabel("")
        self.missing.setObjectName("small")
        self.missing.setWordWrap(True)
        self.ok_btn = None

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(self.info)
        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("Название", self.name)
        form.addRow("Загрузчик", self.loader)
        form.addRow("Версия игры", self.version)
        form.addRow("Память", self.ram)
        lay.addLayout(form)
        lay.addWidget(self.status)
        lay.addWidget(self.missing)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok_btn = bb.button(QDialogButtonBox.Ok)
        self.ok_btn.setText("Создать")
        self.ok_btn.setEnabled(False)
        bb.button(QDialogButtonBox.Cancel).setText("Отмена")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumWidth(520)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._recheck)
        self.loader.currentIndexChanged.connect(self._loader_changed)
        self.version.currentIndexChanged.connect(self._restart_check)
        self._load_versions()

    # --- версии
    def _load_versions(self):
        fixed = self.preset.get("mc_version", "latest")
        self.version.blockSignals(True)
        self.version.clear()
        try:
            versions = core.minecraft_versions(False)
        except Exception as e:  # noqa: BLE001
            self.status.setText(f"Не удалось получить список версий: {core.friendly_error(e)}")
            self.version.blockSignals(False)
            return
        if fixed != "latest" and fixed not in versions:
            versions = [fixed] + versions
        self.version.addItems(versions)
        if fixed != "latest":
            self.version.setCurrentText(fixed)
        self.version.blockSignals(False)
        self._loader_changed()

    def _loader_changed(self, *_):
        """Смена загрузчика: заново подбираем лучшую версию (она зависит от модов под этот загрузчик)."""
        self._tok += 1
        tok, loader = self._tok, self.loader.currentText()
        self.ok_btn.setEnabled(False)
        self.status.setText("Подбираю версию и проверяю моды в каталоге…")
        self.missing.setText("")
        p = self.preset

        def job(t):
            cov = core.preset_coverage(p, loader)
            return {"tok": tok, "loader": loader, "cov": cov,
                    "mc": core.resolve_preset_version(p, loader, cov)}

        t = keep_thread(Task(job))
        t.ok.connect(self._on_resolved)
        t.fail.connect(self._on_failed)
        t.start()

    def _on_resolved(self, res):
        if res["tok"] != self._tok:
            return
        self.cov = res["cov"]
        if self.preset.get("mc_version", "latest") == "latest" and self.version.findText(res["mc"]) >= 0:
            self.version.blockSignals(True)
            self.version.setCurrentText(res["mc"])
            self.version.blockSignals(False)
        self._recheck()

    def _on_failed(self, msg, raw):
        self.status.setText(f"Не удалось проверить моды: {msg} Создать пресет всё равно можно: недоступное пропустится.")
        self.ok_btn.setEnabled(True)

    def _restart_check(self, *_):
        self._timer.start()

    def _recheck(self):
        if self.cov is None:
            return
        loader, mc = self.loader.currentText(), self.version.currentText()
        self.check = core.check_preset(self.preset, mc, loader, self.cov)
        total = len(self.check["found"]) + len(self.check["missing"])
        if total == 0:
            self.status.setText(f"Игра {mc}, {loader}. Без модов.")
        else:
            self.status.setText(f"Для {mc} ({loader}) подойдёт {len(self.check['found'])} из {total}.")
        miss = [e["slug"] for e in self.check["missing"]]
        self.missing.setText("Не найдено под эту версию и пропустится: " + ", ".join(miss) if miss else "")
        self.ok_btn.setEnabled(bool(self.version.currentText()))

    def values(self) -> dict:
        return {"name": self.name.text().strip() or self.preset["name"], "mc": self.version.currentText(),
                "loader": self.loader.currentText(), "ram": self.ram.value(), "precheck": self.check}


class SettingsDialog(QDialog):
    """Настройки лаунчера целиком: внешний вид и поведение. Настройки инстанса живут на его странице."""

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки лаунчера")
        self.cfg = dict(cfg)
        self.theme = QComboBox()
        for k, v in theme.THEME_NAMES.items():
            self.theme.addItem(v, k)
        self.theme.setCurrentIndex(max(0, self.theme.findData(cfg.get("theme"))))

        self.accent = QComboBox()
        for name, hexv in theme.ACCENTS.items():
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
        self.font_px.setRange(11, 20)
        self.font_px.setSuffix(" px")
        self.font_px.setValue(int(cfg.get("font_px", 13)))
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
        form.setSpacing(12)
        form.addRow("Тема", self.theme)
        form.addRow("Акцентный цвет", self.accent)
        form.addRow("Размер шрифта", self.font_px)
        form.addRow("Общие JVM-аргументы", self.jvm)
        form.addRow("При запуске игры", self.launch_action)
        form.addRow(self.upd)
        form.addRow(self.snap)
        form.addRow(b_dir)
        form.addRow(b_reset)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Сохранить")
        bb.button(QDialogButtonBox.Cancel).setText("Отмена")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.setMinimumWidth(480)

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
                "font_px": self.font_px.value(), "global_jvm": self.jvm.text().strip(),
                "launch_action": self.launch_action.currentData(),
                "check_updates_on_open": self.upd.isChecked(), "show_snapshots": self.snap.isChecked()}


def _buttons(dialog, ok_text, cancel_text="Отмена"):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(ok_text)
    bb.button(QDialogButtonBox.Cancel).setText(cancel_text)
    bb.accepted.connect(dialog.accept)
    bb.rejected.connect(dialog.reject)
    return bb


class TextDialog(QDialog):
    """Отчёт или длинный текст с кнопкой «Закрыть»."""

    def __init__(self, title, text, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        view = QPlainTextEdit(text)
        view.setReadOnly(True)
        lay.addWidget(view)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("Закрыть")
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        bb.button(QDialogButtonBox.Close).clicked.connect(self.accept)
        lay.addWidget(bb)
        self.resize(560, 420)


class UpdatePlanDialog(QDialog):
    """Предпросмотр обновлений: что именно и с какой версии на какую; можно снять галочки."""

    def __init__(self, plan, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Обновления модов")
        self.plan = plan
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Найдено обновлений: {len(plan)}. Снимите галочки с того, что трогать не нужно."))
        sub = QLabel("Перед обновлением лаунчер сам сделает бэкап миров. Зависимости обновятся вместе с модами.")
        sub.setObjectName("small")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        self.list = QListWidget()
        for it in plan:
            m = it["entry"]
            item = QListWidgetItem(f"{m['title']}     {it['old'] or '?'}  →  {it['new']}")
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            self.list.addItem(item)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        b_all, b_none = QPushButton("Выбрать все"), QPushButton("Снять все")
        b_all.clicked.connect(lambda: self._set_all(Qt.Checked))
        b_none.clicked.connect(lambda: self._set_all(Qt.Unchecked))
        row.addWidget(b_all)
        row.addWidget(b_none)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(_buttons(self, "Обновить выбранное"))
        self.resize(560, 460)

    def _set_all(self, state):
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(state)

    def selected(self):
        return [self.plan[i] for i in range(self.list.count()) if self.list.item(i).checkState() == Qt.Checked]


class VersionChangeDialog(QDialog):
    """Выбор новой версии игры и загрузчика для существующего инстанса."""

    def __init__(self, inst, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Сменить версию: {inst.name}")
        self.inst = inst
        self.version = QComboBox()
        self.loader = QComboBox()
        self.loader.addItems(core.LOADERS)
        self.loader.setCurrentText(inst.loader)
        try:
            self.version.addItems(core.minecraft_versions(False))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Нет сети?", core.friendly_error(e))
        i = self.version.findText(inst.mc_version)
        if i >= 0:
            self.version.setCurrentIndex(i)
        self.backup = QCheckBox("Сделать бэкап миров перед сменой (рекомендуется)")
        self.backup.setChecked(True)
        warn = QLabel("Сейчас: Minecraft " + f"{inst.mc_version}, {inst.loader}. Моды будут подобраны под новую версию: "
                      "что не найдётся, вам предложат выключить или удалить. Миры, сохранённые на новой версии, "
                      "на старой могут не открыться: вернуться назад поможет только бэкап.")
        warn.setWordWrap(True)
        warn.setObjectName("muted")
        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("Версия игры", self.version)
        form.addRow("Загрузчик", self.loader)
        lay = QVBoxLayout(self)
        lay.addWidget(warn)
        lay.addLayout(form)
        lay.addWidget(self.backup)
        lay.addWidget(_buttons(self, "Продолжить"))
        self.setMinimumWidth(500)

    def accept(self):
        if self.version.currentText() == self.inst.mc_version and self.loader.currentText() == self.inst.loader:
            return QMessageBox.information(self, "Версия", "Это текущая версия и загрузчик. Выберите другие.")
        if not self.backup.isChecked() and QMessageBox.question(
                self, "Без бэкапа?", "Без бэкапа миры не вернуть, если что-то пойдёт не так. Всё равно продолжить?") \
                != QMessageBox.Yes:
            return
        super().accept()

    def values(self):
        return {"mc": self.version.currentText(), "loader": self.loader.currentText(), "backup": self.backup.isChecked()}


class VersionPlanDialog(QDialog):
    """Итог проверки модов под новую версию: что перенесётся и что делать с остальным."""

    def __init__(self, plan, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Смена версии: {plan['mc']} · {plan['loader']}")
        self.plan = plan
        lay = QVBoxLayout(self)
        ok, miss = plan["ok"], plan["missing"]
        lay.addWidget(QLabel(f"Перенесутся с обновлением: {len(ok)}. Не нашлись под {plan['mc']} ({plan['loader']}): {len(miss)}."))
        self.combos = {}
        if miss:
            sub = QLabel("Для каждого из них выберите: выключить (останется в папке, можно вернуть) или удалить.")
            sub.setObjectName("small")
            sub.setWordWrap(True)
            lay.addWidget(sub)
            for m in miss:
                row = QHBoxLayout()
                row.addWidget(QLabel(m["title"]), 1)
                cb = QComboBox()
                cb.addItem("Выключить", "disable")
                cb.addItem("Удалить", "delete")
                row.addWidget(cb)
                self.combos[m["project_id"]] = cb
                lay.addLayout(row)
        self.untracked = None
        if plan["untracked"]:
            self.untracked = QCheckBox(f"Выключить и {len(plan['untracked'])} модов, добавленных вручную: их совместимость я проверить не могу")
            self.untracked.setChecked(True)
            lay.addWidget(self.untracked)
        lay.addWidget(_buttons(self, "Сменить версию"))
        self.setMinimumWidth(520)

    def actions(self):
        acts = {pid: cb.currentData() for pid, cb in self.combos.items()}
        if self.untracked is not None and self.untracked.isChecked():
            acts["__untracked__"] = "disable"
        return acts


class ImportDialog(QDialog):
    """Импорт сборок из CurseForge / Prism / MultiMC / Modrinth App / .minecraft."""

    def __init__(self, candidates, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Импорт из другого лаунчера")
        self.candidates = list(candidates)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(QLabel("Найденные сборки. Импорт копирует моды, конфиги, миры, ресурспаки и шейдеры; "
                             "исходная сборка не трогается."))
        self.list = QListWidget()
        for c in self.candidates:
            mb = c["size"] / 1024 / 1024
            self.list.addItem(f"{c['name']} · {c['source']} · Minecraft {c['mc_version']} · {c['loader']} · "
                              f"модов: {c['mods']} · {mb:.0f} МБ")
        if self.candidates:
            self.list.setCurrentRow(0)
        else:
            self.list.addItem("Сборок не найдено. Укажите папку вручную.")
        lay.addWidget(self.list)
        row = QHBoxLayout()
        b_manual = QPushButton("Указать папку вручную…")
        b_manual.clicked.connect(self._manual)
        row.addWidget(b_manual)
        row.addStretch()
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok_btn = bb.button(QDialogButtonBox.Ok)
        self.ok_btn.setText("Импортировать")
        self.ok_btn.setEnabled(bool(self.candidates))
        bb.button(QDialogButtonBox.Cancel).setText("Отмена")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumSize(560, 380)

    def _manual(self):
        from PySide6.QtWidgets import QFileDialog
        path = QFileDialog.getExistingDirectory(self, "Папка сборки")
        if not path:
            return
        info = core.describe_import_folder(path)
        if not info:
            QMessageBox.warning(self, "Импорт", "В этой папке сборка не опознана: нужны mods/saves или "
                                                "mmc-pack.json / minecraftinstance.json.")
            return
        self.candidates = [info]
        self.list.clear()
        self.list.addItem(f"{info['name']} · {info['source']} · Minecraft {info['mc_version']} · {info['loader']}")
        self.list.setCurrentRow(0)
        self.ok_btn.setEnabled(True)

    def selected(self):
        row = self.list.currentRow()
        return self.candidates[row] if 0 <= row < len(self.candidates) else None


class ProfileDialog(QDialog):
    """Профиль: статистика, достижения, серверы с пингом, лента событий, галерея."""

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main = main
        self.setWindowTitle("Профиль игрока")
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        nick = main.cfg.get("nick", "Player")
        stats = core.profile_stats(main.instances)
        hours = stats["play_seconds"] / 3600
        lay.addWidget(QLabel(f"<b>{nick}</b> · OpenLauncher {core.__version__}"))
        lay.addWidget(QLabel(f"Инстансов: {stats['instances']} · запусков: {stats['launches']} · "
                             f"время в игре: {hours:.1f} ч · модов установлено: {stats['mods']}"
                             + (f" · любимая сборка: {stats['favourite']}" if stats["favourite"] else "")))
        earned = set(core.earned_achievements(main.cfg, main.instances))
        lines = [f"{'🏆' if key in earned else '🔒'} {title} — {desc}"
                 for key, title, desc in core.ACHIEVEMENTS]
        lay.addWidget(QLabel("<b>Достижения</b>\n" + "\n".join(lines)))
        lay.addWidget(QLabel("<b>Серверы</b> (адрес host[:port], пинг по кнопке)"))
        self.servers = QListWidget()
        for addr in main.cfg.get("servers") or []:
            self.servers.addItem(addr)
        lay.addWidget(self.servers)
        row = QHBoxLayout()
        self.addr = QLineEdit()
        self.addr.setPlaceholderText("mc.example.com")
        b_add = QPushButton("Добавить")
        b_add.clicked.connect(self._add_server)
        b_ping = QPushButton("Проверить пинг")
        b_ping.clicked.connect(self._ping)
        b_join = QPushButton("Зайти с выбранной сборки")
        b_join.clicked.connect(self._join)
        for w in (self.addr, b_add, b_ping, b_join):
            row.addWidget(w)
        lay.addLayout(row)
        events = main.cfg.get("events") or []
        if events:
            lay.addWidget(QLabel("<b>Лента событий</b>\n" + "\n".join(e["text"] for e in events[-8:])))
        shots = core.all_screenshots(main.instances, 20)
        lay.addWidget(QLabel(f"Скриншотов по всем инстансам: {len(shots)}"))
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumSize(620, 520)

    def _save_servers(self):
        self.main.cfg["servers"] = [self.servers.item(i).text() for i in range(self.servers.count())]
        core.save_config(self.main.cfg)

    def _add_server(self):
        addr = self.addr.text().strip()
        if addr:
            self.servers.addItem(addr)
            self.addr.clear()
            self._save_servers()

    def _current(self):
        item = self.servers.currentItem()
        return item.text() if item else self.addr.text().strip()

    def _ping(self):
        addr = self._current()
        if not addr:
            return
        def done(res):
            QMessageBox.information(self, "Сервер", f"{addr}\nОнлайн: {res['players']}/{res['max']} · "
                                                    f"пинг {res['latency_ms']} мс · {res['version']}\n{res['motd']}")
        self.main.run_task(lambda t: core.ping_server(addr), done, title="Проверяю сервер")

    def _join(self):
        addr = self._current()
        inst = self.main.inst_page.inst or (self.main.instances[0] if self.main.instances else None)
        if addr and inst:
            inst.server = addr
            inst.save()
            self.accept()
            self.main.play(inst)
