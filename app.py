"""OpenLauncher: главное окно. Запуск: python app.py"""
import os
import re
import sys
import threading
import time
import traceback
from collections import deque
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLineEdit, QMainWindow,
    QMenu, QMessageBox, QStackedWidget, QVBoxLayout, QWidget)

import core
import theme
from dialogs import (ImportDialog, NewInstanceDialog, PresetDialog, ProfileDialog, SettingsDialog,
                     TextDialog, VersionChangeDialog, VersionPlanDialog)
from pages import CatalogPage, HomePage, InstancePage
from widgets import (LogDock, LogReader, ProgressPanel, Task, button, keep_thread, label, shutdown_threads,
                     stage_ru)

NICK_RE = re.compile(r"[A-Za-z0-9_]{3,16}")
PAGE_HOME, PAGE_INSTANCE, PAGE_CATALOG = 0, 1, 2


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(core.APP_NAME)
        self.resize(1160, 760)
        self.setMinimumSize(980, 640)
        self.setAcceptDrops(True)
        self.cfg = core.load_config()
        self.instances: list[core.Instance] = []
        self.tasks: list[Task] = []
        self.heavy = None                      # текущая долгая операция (установка и т.п.)
        self.proc = None
        self.tail = deque(maxlen=80)
        self.stopped, self.run_start, self.run_inst = False, 0.0, None
        self.checked: set[str] = set()
        self.nick_edits: list[tuple[QLineEdit, object]] = []
        self._titlebar_done = False
        self._build_ui()
        self.reload()
        if not self.cfg.get("first_launch"):
            self.cfg["first_launch"] = time.time()
            core.save_config(self.cfg)
        self._check_launcher_update()
        self.show_page(PAGE_HOME)
        for key, fn in (("Ctrl+N", self.new_instance), ("Ctrl+F", self.focus_search),
                        ("Ctrl+,", self.open_settings), ("F5", self.reload)):
            QShortcut(QKeySequence(key), self, activated=fn)

    # ------------------------------------------------------------------ каркас
    def _build_ui(self):
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(240)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(14, 18, 14, 14)
        sl.setSpacing(6)
        brand = QHBoxLayout()
        logo = label("")
        logo.setPixmap(theme.make_app_icon().pixmap(34, 34))
        logo.setFixedSize(34, 34)
        brand.addWidget(logo)
        brand.addWidget(label("OpenLauncher", "h2"), 1)
        sl.addLayout(brand)
        sl.addSpacing(14)
        self.nav_home = button("Главная", nav=True, checkable=True)
        self.nav_cat = button("Каталог", nav=True, checkable=True)
        grp = QButtonGroup(self)
        for b in (self.nav_home, self.nav_cat):
            grp.addButton(b)
            sl.addWidget(b)
        self.nav_home.clicked.connect(self.go_home)
        self.nav_cat.clicked.connect(lambda: self.open_catalog(self.inst_page.inst))
        sl.addStretch()
        sl.addWidget(label("Ваш ник", "small"))
        nick, err = QLineEdit(), label("", "error", wrap=True)
        self.bind_nick(nick, err)
        sl.addWidget(nick)
        sl.addWidget(err)
        sl.addSpacing(6)
        b_profile = button("👤  Профиль", nav=True)
        b_profile.setToolTip("Статистика, достижения, серверы")
        b_profile.clicked.connect(self.open_profile)
        sl.addWidget(b_profile)
        b_set = button("⚙  Настройки", nav=True)
        b_set.setToolTip("Настройки лаунчера: тема, цвета, поведение")
        b_set.clicked.connect(self.open_settings)
        sl.addWidget(b_set)
        root.addWidget(side)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.stack = QStackedWidget()
        self.home, self.inst_page, self.catalog = HomePage(self), InstancePage(self), CatalogPage(self)
        for p in (self.home, self.inst_page, self.catalog):
            self.stack.addWidget(p)
        right.addWidget(self.stack, 1)
        self.progress = ProgressPanel()
        self.progress.cancel.connect(self.cancel_heavy)
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(28, 0, 28, 10)
        wl.addWidget(self.progress)
        right.addWidget(wrap)
        self.dock = LogDock()
        right.addWidget(self.dock)
        root.addLayout(right, 1)
        self.setCentralWidget(central)

    def showEvent(self, e):
        super().showEvent(e)
        if not self._titlebar_done:
            self._titlebar_done = True
            theme.set_dark_titlebar(self, self.cfg)

    def closeEvent(self, e):
        if self.game_running():                # закрыть лаунчер = оборвать вывод игры: сворачиваем
            e.ignore()
            self.showMinimized()
            self.toast("Игра ещё запущена. Закройте её, и лаунчер можно будет закрыть.")
        else:
            e.accept()

    # ------------------------------------------------------------------ ник
    def bind_nick(self, edit, err):
        edit.setText(self.cfg.get("nick", "Player"))
        edit.setMaxLength(16)
        edit.setPlaceholderText("3–16 символов: латиница, цифры, _")
        self.nick_edits.append((edit, err))
        edit.textEdited.connect(lambda text, e=edit: self._nick_edited(e, text))

    def _nick_edited(self, source, text):
        for ed, _ in self.nick_edits:
            if ed is not source:
                ed.blockSignals(True)
                ed.setText(text)
                ed.blockSignals(False)
        if NICK_RE.fullmatch(text.strip()):
            self._set_nick_error("")
            self.cfg["nick"] = text.strip()
            core.save_config(self.cfg)
        else:
            self._set_nick_error("Ник: 3–16 символов, латиница, цифры и _" if text.strip() else "Введите ник")

    def _set_nick_error(self, msg):
        for _, err in self.nick_edits:
            err.setText(msg)

    def valid_nick(self):
        n = self.nick_edits[0][0].text().strip()
        if NICK_RE.fullmatch(n):
            self._set_nick_error("")
            return n
        self._set_nick_error("Ник: 3–16 символов, латиница, цифры и _")
        self.nick_edits[0][0].setFocus()
        return None

    # ------------------------------------------------------------------ навигация
    def show_page(self, idx):
        self.stack.setCurrentIndex(idx)
        theme.fade_in(self.stack.currentWidget())
        self.nav_home.setChecked(idx != PAGE_CATALOG)
        self.nav_cat.setChecked(idx == PAGE_CATALOG)

    def go_home(self):
        self.home.refresh()
        self.show_page(PAGE_HOME)

    def open_instance(self, inst):
        self.inst_page.set_instance(inst)
        self.show_page(PAGE_INSTANCE)

    def open_catalog(self, inst=None, kind=None):
        self.catalog.open(inst, kind)
        self.show_page(PAGE_CATALOG)

    def focus_search(self):
        if self.stack.currentIndex() == PAGE_CATALOG:
            self.catalog.q.setFocus()
        else:
            self.home.focus_search()

    def reload(self):
        self.instances = core.list_instances()
        self.home.refresh()
        self.catalog.refresh_targets()
        cur = self.inst_page.inst
        if cur:
            fresh = next((i for i in self.instances if i.name == cur.name), None)
            self.inst_page.inst = fresh
            if fresh:
                self.inst_page.update_header()
            elif self.stack.currentIndex() == PAGE_INSTANCE:
                self.show_page(PAGE_HOME)

    def refresh_home(self):
        self.home.refresh()

    def after_content_change(self, inst):
        cur = self.inst_page.inst
        if cur and cur.name == inst.name and self.stack.currentIndex() == PAGE_INSTANCE:
            self.inst_page.refresh_tab()
        self.home.refresh()

    def find(self, name):
        return next((i for i in self.instances if i.name == name), None)

    # ------------------------------------------------------------------ сообщения
    def log(self, text):
        self.dock.append(text)

    def toast(self, text):
        self.dock.say(text)
        self.dock.append(text)

    def copy_text(self, text):
        QApplication.clipboard().setText(text)
        self.toast("Скопировано")

    def show_error(self, msg):
        if msg == "Отменено":
            return
        self.dock.expand()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Не получилось")
        box.setText(msg)
        b_log = box.addButton("Показать лог", QMessageBox.ActionRole)
        box.addButton("Закрыть", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is b_log:
            self.dock.expand()
            sb = self.dock.view.verticalScrollBar()
            sb.setValue(sb.maximum())

    def on_unhandled(self, msg, details):
        """Сюда попадает любая необработанная ошибка: приложение продолжает работать."""
        try:
            self.dock.append(details)
            self.dock.expand()
            self.show_error(f"Что-то пошло не так: {msg}\nПодробности записаны в журнал и в файл {core.ERROR_LOG.name}.")
        except Exception:  # noqa: BLE001
            pass

    def info(self, title, text):
        QMessageBox.information(self, title, text)

    def confirm(self, title, text, ok_text="ОК") -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(title)
        box.setText(text)
        yes = box.addButton(ok_text, QMessageBox.AcceptRole)
        box.addButton("Отмена", QMessageBox.RejectRole)
        box.exec()
        return box.clickedButton() is yes

    # ------------------------------------------------------------------ задачи
    def run_task(self, fn, on_ok=None, title="", progress=False, silent=False, on_fail=None):
        """progress=True: долгая операция с панелью этапов, процентами и кнопкой «Отмена»."""
        if progress and self.heavy is not None:
            self.toast("Дождитесь окончания текущей операции")
            return None
        t = keep_thread(Task(fn))
        t.status.connect(self._on_status)
        if progress:
            t.progress.connect(self.progress.set_progress)
            t.status.connect(lambda s: self.progress.set_stage(stage_ru(s)))
            self.heavy = t
            self.progress.begin(title)
            self.dock.expand()
        t.ok.connect(lambda r: self._task_ok(r, on_ok, progress))
        t.fail.connect(lambda msg, raw: self._task_fail(msg, raw, silent, on_fail, progress))
        self.tasks = [x for x in self.tasks if not x.isFinished()]   # ссылки отпускаем только у завершённых
        self.tasks.append(t)
        t.start()
        return t

    def _on_status(self, s):
        self.dock.say(s)
        self.dock.append(s)

    def _task_ok(self, result, on_ok, progress):
        if progress:
            self.heavy = None
            self.progress.finish()
        if on_ok:
            try:
                on_ok(result)
            except Exception as e:  # noqa: BLE001  (ошибка в обработчике результата не должна ломать окно)
                self.on_unhandled(core.friendly_error(e), traceback.format_exc())

    def _task_fail(self, msg, raw, silent, on_fail, progress):
        if progress:
            self.heavy = None
            self.progress.finish()
        if raw == "cancelled":
            self.toast("Отменено")
        else:
            self.log(raw)
        if on_fail:
            try:
                on_fail(msg)
            except Exception as e:  # noqa: BLE001
                self.on_unhandled(core.friendly_error(e), traceback.format_exc())
        elif raw != "cancelled":
            if silent:
                self.dock.say(msg)
            else:
                self.show_error(msg)

    def cancel_heavy(self):
        if self.heavy:
            self.heavy.cancel()
            self.progress.stage.setText("Отменяю…")
            self.progress.cancel_btn.setEnabled(False)

    # ------------------------------------------------------------------ запуск игры
    def game_running(self):
        return self.proc is not None and self.proc.poll() is None

    def is_running(self, inst):
        return self.game_running() and self.run_inst is not None and self.run_inst.name == inst.name

    def play(self, inst):
        if inst is None:
            return
        if self.game_running():
            if self.is_running(inst):
                self.stopped = True
                self.proc.terminate()
            else:
                self.toast("Уже запущена другая игра")
            return
        nick = self.valid_nick()
        if not nick:
            return
        self.cfg.update(nick=nick, last_instance=inst.name)
        core.save_config(self.cfg)
        if inst.installed:
            return self._launch(inst, nick)

        def done(_):
            self.reload()
            self._launch(self.find(inst.name) or inst, nick)

        self.run_task(lambda t: core.install_instance(inst, t.callbacks()), done,
                      title=f"Устанавливаю «{inst.name}»", progress=True)

    def _launch(self, inst, nick):
        try:
            proc = core.launch(inst, nick)
        except Exception as e:  # noqa: BLE001
            self.log(f"{type(e).__name__}: {e}")
            return self.show_error(core.friendly_error(e))
        inst.launches += 1
        inst.save()
        self._award_achievements()
        self.proc, self.run_inst = proc, inst
        self.stopped, self.run_start = False, time.time()
        self.tail.clear()
        self.reader = keep_thread(LogReader(proc))
        self.reader.line.connect(self._on_game_line)
        self.reader.ended.connect(self._on_game_end)
        self.reader.start()
        self.dock.expand()
        self.toast(f"Запускаю «{inst.name}»…")
        self._refresh_running()
        if self.cfg.get("launch_action") == "minimize":
            self.showMinimized()

    def _refresh_running(self):
        self.home.refresh()
        self.inst_page.update_play()

    def _on_game_line(self, ln):
        self.tail.append(ln)
        self.dock.append(ln)

    def _on_game_end(self, code):
        if self.cfg.get("launch_action") == "minimize":
            self.showNormal()
            self.activateWindow()
        it = self.run_inst
        if it:
            fresh = self.find(it.name) or it
            fresh.play_seconds += int(time.time() - self.run_start)
            fresh.last_played = time.time()
            fresh.save()
        self.reload()
        self._refresh_running()
        if code != 0 and not self.stopped:
            text = "\n".join(self.tail)
            hints = core.diagnose(text)
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("Игра закрылась с ошибкой")
            box.setText((hints or "Причину по логу определить не удалось.") + f"\n\nКод выхода: {code}.")
            b_log = box.addButton("Показать лог", QMessageBox.ActionRole)
            b_cp = box.addButton("Скопировать лог", QMessageBox.ActionRole)
            box.addButton("Закрыть", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is b_log:
                self.dock.expand()
            elif box.clickedButton() is b_cp:
                self.copy_text(text)

    # ------------------------------------------------------------------ создание и импорт
    def new_instance(self):
        d = NewInstanceDialog(self.cfg, self)
        if d.exec():
            inst = d.result_instance()
            inst.save()
            self._open_created(inst.name)
            self.toast("Инстанс создан. Нажмите «Играть»: игра и Java скачаются при первом запуске.")

    def _open_created(self, name):
        self.reload()
        inst = self.find(name)
        if inst:
            self.open_instance(inst)

    def create_from_preset(self, preset):
        d = PresetDialog(preset, self.cfg, self)
        if not d.exec():
            return
        v = d.values()

        def job(t):
            return core.create_from_preset(preset, t.callbacks(), t.status.emit, lambda: t.cancelled,
                                           mc=v["mc"], loader=v["loader"], name=v["name"], ram=v["ram"],
                                           precheck=v["precheck"])

        def done(res):
            inst, failed = res
            core.log_event(self.cfg, f"Создан инстанс «{inst.name}» из пресета")
            core.save_config(self.cfg)
            self._open_created(inst.name)
            self._award_achievements("preset")
            self.toast(f"Готово: «{inst.name}» ({inst.mc_version}, {inst.loader}). Нажмите «Играть».")
            if failed:
                self.info("Часть не поставилась",
                          f"Для {inst.mc_version} не поставилось: {', '.join(failed)}.\n"
                          "Остальное установлено, инстанс готов к запуску.")

        self.run_task(job, done, title=f"Создаю «{v['name']}»", progress=True)

    # ------------------------------------------------------------------ обновления и смена версии
    def show_report(self, title, lines):
        TextDialog(title, "\n".join(lines), self).exec()

    def apply_updates(self, inst, items, after=None):
        def job(t):
            return core.apply_updates(inst, items, t.status.emit, lambda: t.cancelled)

        def done(rep):
            lines = [f"Обновлено: {len(rep['updated'])}"] + [f"  • {t}: {o or '?'} → {n}" for t, o, n in rep["updated"]]
            if rep["failed"]:
                lines += ["", f"Не получилось: {len(rep['failed'])} (старые файлы на месте)"]
                lines += [f"  • {t}: {why}" for t, why in rep["failed"]]
            if after:
                after(rep)
            self.toast(f"Обновлено: {len(rep['updated'])}" + (f", ошибок: {len(rep['failed'])}" if rep["failed"] else ""))
            if rep["failed"] or len(rep["updated"]) > 1:
                self.show_report("Итоги обновления", lines)

        self.run_task(job, done, title="Обновляю моды", progress=True)

    def change_version(self, inst):
        d = VersionChangeDialog(inst, self)
        if not d.exec():
            return
        v = d.values()

        def planned(plan):
            pd = VersionPlanDialog(plan, self)
            if not pd.exec():
                return self.toast("Смена версии отменена, ничего не изменено")
            actions = pd.actions()

            def job(t):
                return core.apply_version_change(inst, plan, actions, t.callbacks(), t.status.emit,
                                                 lambda: t.cancelled, backup=v["backup"])

            def done(rep):
                self.reload()
                fresh = self.find(inst.name)
                if fresh and self.stack.currentIndex() == PAGE_INSTANCE:
                    self.inst_page.set_instance(fresh)
                lines = [f"Теперь: Minecraft {inst.mc_version}, {inst.loader}", "",
                         f"Перенесено с обновлением: {len(rep['updated'])}"]
                lines += [f"  • {t}: {o or '?'} → {n}" for t, o, n in rep["updated"]]
                for key, name in (("disabled", "Выключено (не нашлось под новую версию)"), ("deleted", "Удалено")):
                    if rep[key]:
                        lines += ["", f"{name}: {len(rep[key])}"] + [f"  • {t}" for t in rep[key]]
                if rep["failed"]:
                    lines += ["", "Не скачалось, выключено:"] + [f"  • {t}: {why}" for t, why in rep["failed"]]
                if rep["untracked"]:
                    lines += ["", f"Добавлены вручную ({len(rep['untracked'])}): проверьте сами:"] + [f"  • {f}" for f in rep["untracked"]]
                self.toast(f"Версия изменена: {inst.mc_version} · {inst.loader}")
                self.show_report("Смена версии завершена", lines)

            self.run_task(job, done, title=f"Меняю версию на {plan['mc']}", progress=True)

        self.run_task(lambda t: core.plan_version_change(inst, v["mc"], v["loader"]), planned,
                      title="Проверяю моды под новую версию", progress=True)

    def install_modpack(self, pid, title):
        def done(inst):
            self._open_created(inst.name)
            self.toast(f"Сборка «{inst.name}» готова. Нажмите «Играть».")

        self.run_task(lambda t: core.install_modpack(pid, title, t.callbacks()), done,
                      title=f"Устанавливаю сборку «{title}»", progress=True)

    def import_mrpack(self, path=None):
        if not isinstance(path, str):
            path, _ = QFileDialog.getOpenFileName(self, "Сборка Modrinth", "", "Сборка (*.mrpack)")
        if path:
            def done(inst):
                self._open_created(inst.name)
                self.toast(f"Сборка «{inst.name}» готова.")

            self.run_task(lambda t: core.import_mrpack(path, callback=t.callbacks()), done,
                          title="Импортирую сборку", progress=True)

    def import_preset(self, path=None):
        if not isinstance(path, str):
            path, _ = QFileDialog.getOpenFileName(self, "Импорт пресета", "", "JSON (*.json)")
        if not path:
            return
        try:
            inst, mods = core.import_preset(path)
        except Exception as e:  # noqa: BLE001
            return self.show_error(core.friendly_error(e))
        self.reload()

        def job(t):
            core.install_instance(inst, t.callbacks())
            failed = []
            for m in mods:
                if t.cancelled:
                    raise core.Cancelled()
                t.status.emit(f"Ставлю мод: {m['title']}")
                try:
                    core.install_mod(inst, m["project_id"], m["title"], m.get("kind", "mod"))
                except Exception:  # noqa: BLE001
                    failed.append(m["title"])
            return failed

        def done(failed):
            self._open_created(inst.name)
            if failed:
                self.info("Часть модов не поставилась", "\n".join(failed))

        self.run_task(job, done, title=f"Создаю «{inst.name}» из пресета", progress=True)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if p.lower().endswith(".mrpack"):
                self.import_mrpack(p)
            elif p.lower().endswith(".json"):
                self.import_preset(p)

    # ------------------------------------------------------------------ действия над инстансом
    def toggle_pin(self, inst):
        inst.pinned = not inst.pinned
        inst.save()
        self.reload()

    def open_profile(self):
        ProfileDialog(self, self).exec()

    def _award_achievements(self, extra=None):
        earned = set(core.earned_achievements(self.cfg, self.instances))
        if extra:
            earned.add(extra)
        new = earned - set(self.cfg.get("achievements") or [])
        if new:
            self.cfg["achievements"] = sorted(earned)
            titles = {k: t for k, t, _ in core.ACHIEVEMENTS}
            for key in sorted(new):
                self.toast(f"🏆 Достижение: {titles.get(key, key)}")
                core.log_event(self.cfg, f"Достижение: {titles.get(key, key)}")
            core.save_config(self.cfg)

    def _check_launcher_update(self):
        if not self.cfg.get("update_check", True):
            return
        if time.time() < float(self.cfg.get("update_dismissed_until") or 0):
            return
        def done(info):
            if not info:
                return
            box = QMessageBox(self)
            box.setWindowTitle("Обновление OpenLauncher")
            text = f"Доступна версия {info['version']} (у вас {core.__version__}). Обновить сейчас?"
            if info.get("notes"):
                text += f"\n\n{info['notes']}"
            box.setText(text)
            b_up = box.addButton("Обновить", QMessageBox.AcceptRole)
            box.addButton("Позже", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is b_up:
                install = core.portable_install_dir()
                if info.get("asset_url") and install is not None \
                        and info["asset_name"].lower().endswith(".zip"):
                    def work(t):
                        path = core.download_launcher_update(info)
                        return core.apply_portable_update(path, install)
                    self.run_task(work, self._update_installed,
                                  title=f"Обновляю до {info['version']}", progress=True)
                elif info.get("asset_url") and sys.platform == "win32":
                    self.run_task(lambda t: core.download_launcher_update(info),
                                  lambda path: (self.toast(f"Обновление скачано: {path}. Закройте лаунчер и запустите новый файл."),
                                                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))),
                                  title="Скачиваю обновление", progress=True)
                elif info.get("url"):
                    QDesktopServices.openUrl(QUrl(info["url"]))
            else:
                self.cfg["update_dismissed_until"] = time.time() + 86400
                core.save_config(self.cfg)

    def _update_installed(self, count):
        box = QMessageBox(self)
        box.setWindowTitle("Обновление готово")
        box.setText(f"Обновление установлено ({count} файлов). Перезапустить лаунчер сейчас?")
        b_yes = box.addButton("Перезапустить", QMessageBox.AcceptRole)
        box.addButton("Позже", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is b_yes:
            import subprocess
            env = dict(os.environ)
            env.pop("OPENLAUNCHER_STARTED", None)
            subprocess.Popen([sys.executable], cwd=str(Path(sys.executable).parent),
                             env=env, close_fds=True)
            QApplication.instance().quit()
        self.run_task(lambda t: core.check_launcher_update(), done, silent=True)

    def import_other_launcher(self):
        def found(candidates):
            d = ImportDialog(candidates, self)
            if not d.exec() or not d.selected():
                return
            info = d.selected()
            def done(inst):
                core.log_event(self.cfg, f"Импортирована сборка «{inst.name}» из {info['source']}")
                core.save_config(self.cfg)
                self._open_created(inst.name)
                self._award_achievements("imported")
                self.toast(f"Импортировано: «{inst.name}». Нажмите «Играть»: игра и загрузчик скачаются сами.")
            self.run_task(lambda t: core.import_instance_folder(info, t.status.emit, lambda: t.cancelled),
                          done, title=f"Импортирую «{info['name']}»", progress=True)
        self.run_task(lambda t: core.find_import_candidates(), found, title="Ищу сборки других лаунчеров")

    def instance_menu(self, inst, pos):
        m = QMenu(self)
        m.addAction("Открыть", lambda: self.open_instance(inst))
        m.addAction("Остановить" if self.is_running(inst) else "Играть", lambda: self.play(inst))
        m.addSeparator()
        m.addAction("Переименовать…", lambda: self.rename_instance(inst))
        m.addAction("Сделать копию", lambda: self.duplicate_instance(inst))
        m.addAction("Открепить" if inst.pinned else "Закрепить", lambda: self.toggle_pin(inst))
        m.addAction("Открыть папку", lambda: self.open_sub(inst, ""))
        m.addSeparator()
        m.addAction("Удалить…", lambda: self.delete_instance(inst))
        m.exec(pos)

    def rename_instance(self, inst):
        name, ok = QInputDialog.getText(self, "Переименовать", "Новое название:", text=inst.name)
        if ok and name.strip():
            try:
                core.rename_instance(inst, name)
            except OSError as e:
                return self.show_error(core.friendly_error(e))
            self.reload()
            fresh = self.find(inst.name)
            if fresh and self.stack.currentIndex() == PAGE_INSTANCE:
                self.inst_page.set_instance(fresh)

    def duplicate_instance(self, inst):
        name, ok = QInputDialog.getText(self, "Копия", "Название копии:", text=f"{inst.name} (копия)")
        if ok and name.strip():
            self.run_task(lambda t: core.duplicate_instance(inst, name.strip()),
                          lambda n: (self.reload(), self.toast(f"Копия «{n.name}» создана")))

    def change_icon(self, inst):
        path, _ = QFileDialog.getOpenFileName(self, "Иконка", "", "Изображения (*.png *.jpg *.jpeg *.webp)")
        if path:
            core.set_icon(inst, path)
            self.reload()
            self.inst_page.update_header()

    def export_preset(self, inst):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт пресета", f"{inst.name}.json", "JSON (*.json)")
        if path:
            core.export_preset(inst, path)
            self.toast("Пресет сохранён")

    def export_mrpack(self, inst):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт сборки", f"{inst.name}.mrpack", "Сборка (*.mrpack)")
        if path:
            self.run_task(lambda t: core.export_mrpack(inst, path), lambda _: self.toast("Сборка сохранена"))

    def open_sub(self, inst, sub):
        p = inst.dir / sub if sub else inst.dir
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def delete_instance(self, inst):
        if self.is_running(inst):
            return self.toast("Сначала закройте игру")
        if self.confirm("Удалить инстанс?",
                        f"«{inst.name}» будет удалён вместе с модами, мирами и скриншотами. Это нельзя отменить.",
                        "Удалить"):
            core.delete_instance(inst)
            if self.inst_page.inst and self.inst_page.inst.name == inst.name:
                self.inst_page.inst = None
            self.reload()
            self.go_home()

    # ------------------------------------------------------------------ настройки лаунчера
    def open_settings(self):
        d = SettingsDialog(self.cfg, self)
        if d.exec():
            self.cfg.update(d.values())
            core.save_config(self.cfg)
            self.apply_theme()
            self.toast("Настройки лаунчера сохранены")

    def apply_theme(self):
        QApplication.instance().setStyleSheet(theme.build_style(self.cfg))
        theme.set_dark_titlebar(self, self.cfg)
        self.home.refresh()


_guard_busy = False


def install_crash_guard(get_window):
    """Ни одного голого traceback: ошибка пишется в файл и показывается окном, лаунчер живёт дальше.
    В сборке без консоли (--noconsole) sys.stderr равен None, и без этого первая же ошибка в слоте убивает окно."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))

    def handle(exc_type, exc, tb):
        global _guard_busy
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            with open(core.ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n{text}\n")
        except Exception:  # noqa: BLE001
            pass
        w = get_window()
        if w is not None and not _guard_busy:
            _guard_busy = True
            try:
                w.on_unhandled(core.friendly_error(exc), text)
            finally:
                _guard_busy = False

    sys.excepthook = handle
    threading.excepthook = lambda args: handle(args.exc_type, args.exc_value, args.exc_traceback)


def main():
    qa = QApplication(sys.argv)
    qa.setApplicationName(core.APP_NAME)
    qa.setWindowIcon(theme.make_app_icon())
    qa.setStyleSheet(theme.build_style(core.load_config()))
    qa.aboutToQuit.connect(shutdown_threads)
    holder = []
    install_crash_guard(lambda: holder[0] if holder else None)
    w = Main()
    holder.append(w)
    w.show()
    sys.exit(qa.exec())


if __name__ == "__main__":
    main()
