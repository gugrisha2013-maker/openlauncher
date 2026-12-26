"""Диалоги: создание инстанса и настройки лаунчера (тема, поведение)."""
from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSpinBox)

import core
import theme


class NewInstanceDialog(QDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Новый инстанс")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Например: Выживание с друзьями")
        self.version = QComboBox()
        self.snap = QCheckBox("Показывать снапшоты")
        self.snap.setChecked(bool(cfg.get("show_snapshots")))
        self.loader = QComboBox()
        self.loader.addItems(core.LOADERS)
        self.hint = QLabel("")
        self.hint.setObjectName("small")
        self.hint.setWordWrap(True)
        self.snap.toggled.connect(self.fill_versions)
        self.loader.currentIndexChanged.connect(self.update_hint)
        self.fill_versions()
        self.update_hint()

        form = QFormLayout(self)
        form.setSpacing(12)
        form.addRow("Название", self.name)
        form.addRow("Версия игры", self.version)
        form.addRow("", self.snap)
        form.addRow("Загрузчик", self.loader)
        form.addRow("", self.hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Создать")
        bb.button(QDialogButtonBox.Cancel).setText("Отмена")
        bb.accepted.connect(self.check)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.setMinimumWidth(440)

    def update_hint(self, *_):
        self.hint.setText({
            "Vanilla": "Чистая игра без модов.",
            "Fabric": "Лёгкий загрузчик: большинство современных модов и оптимизации (Sodium, Lithium).",
            "Quilt": "Совместим с модами Fabric, плюс свои.",
            "Forge": "Классический загрузчик, много старых модов.",
            "NeoForge": "Современный наследник Forge для новых версий игры.",
        }.get(self.loader.currentText(), ""))

    def fill_versions(self):
        self.version.clear()
        try:
            self.version.addItems(core.minecraft_versions(self.snap.isChecked()))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Нет сети?", f"Не удалось получить список версий:\n{core.friendly_error(e)}")

    def check(self):
        mc, ld = self.version.currentText(), self.loader.currentText()
        if not self.name.text().strip():
            return QMessageBox.warning(self, "Название", "Введите название инстанса")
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
