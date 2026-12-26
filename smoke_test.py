"""Офлайн-проверка лаунчера (без сети и без запуска игры): логика, пресеты, интерфейс.
Запуск:  python smoke_test.py      (на Linux без экрана:  QT_QPA_PLATFORM=offscreen python smoke_test.py)
Данные пишутся во временную папку, настоящие инстансы не трогаются.
Сеть и установка игры подменяются заглушками, поэтому тест НЕ доказывает, что реальная загрузка работает."""
import json
import os
import sys
import tempfile
import zipfile

_tmp = tempfile.mkdtemp()
os.environ["HOME"] = os.environ["USERPROFILE"] = _tmp   # core берёт Path.home()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import core  # noqa: E402

ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "FAIL ") + name)


# ===== логика: инстансы, моды, миры, экспорт
i = core.Instance("Test", "1.21.1", "NeoForge", version_id="neoforge-21.1.77")
i.save()
check("offline uuid", core.offline_uuid("Notch") == "b50ad385-829d-3141-a216-7e7d7539ba7f")
(i.dir / "saves" / "W").mkdir(parents=True)
(i.dir / "saves" / "W" / "level.dat").write_bytes(b"x" * 100)
md = core.kind_dir(i, "mod")
md.mkdir(parents=True, exist_ok=True)
(md / "a.jar").write_bytes(b"jar")
(md / "manual.jar").write_bytes(b"m")
i.mods.append({"project_id": "P", "title": "A", "filename": "a.jar", "version": "1", "version_id": "v",
               "kind": "mod", "url": "https://cdn.modrinth.com/a.jar", "sha1": "1" * 40,
               "sha512": "2" * 128, "size": 3})
i.save()
check("list_installed", {m["filename"] for m in core.list_installed(i)} == {"a.jar", "manual.jar"})
core.toggle_entry(i, "mod", "a.jar")
check("toggle off", (md / "a.jar.disabled").exists())
core.toggle_entry(i, "mod", "a.jar")
check("toggle on", (md / "a.jar").exists())
b = core.backup_worlds(i)
(i.dir / "saves" / "W" / "level.dat").write_bytes(b"CHANGED")
core.restore_backup(i, b)
check("restore backup", len((i.dir / "saves" / "W" / "level.dat").read_bytes()) == 100)
core.export_mrpack(i, os.path.join(_tmp, "t.mrpack"))
idx = json.loads(zipfile.ZipFile(os.path.join(_tmp, "t.mrpack")).read("modrinth.index.json"))
check("mrpack export", idx["dependencies"].get("neoforge") == "21.1.77" and len(idx["files"]) == 1)
core.rename_instance(i, "Renamed")
check("rename", i.dir.name == "Renamed" and i.dir.exists())
check("diagnose", "памяти" in core.diagnose("java.lang.OutOfMemoryError"))

# ===== понятные ошибки, память
import requests  # noqa: E402

check("friendly: нет сети", "интернет" in core.friendly_error(requests.exceptions.ConnectionError()))
check("friendly: отмена", core.friendly_error(core.Cancelled()) == "Отменено")
check("RAM: потолок и минимум", 1024 <= core.recommended_ram("Fabric", 80) <= core.max_game_ram_mb())
check("RAM: ваниль меньше модов", core.recommended_ram("Vanilla") <= core.recommended_ram("Fabric", 10))

# ===== пресеты (сеть и установка подменены)
presets = core.load_presets()
check("6 встроенных пресетов", len(presets) == 6 and all({"name", "desc", "loader"} <= set(p) for p in presets))
by_id = {p["id"]: p for p in presets}
check("пресет «Оптимизация»: Sodium и Fabric", by_id["optimization"]["loader"] == "Fabric"
      and "sodium" in by_id["optimization"]["mods"])
check("классика: старые версии", by_id["classic-1122"]["mc_version"] == "1.12.2"
      and by_id["classic-1165"]["mc_version"] == "1.16.5")

installed_slugs = []


class FakeResp:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data

    def raise_for_status(self):
        pass


core.minecraft_versions = lambda snapshots=False: ["1.21.4", "1.21.1", "1.20.1"]
core.loader_supports = lambda loader, mc: not (loader == "Fabric" and mc == "1.21.4")
core._http.get = lambda url, **kw: FakeResp({"game_versions": ["1.21.4", "1.21.1"]})
core.install_instance = lambda inst, cb=None: (setattr(inst, "version_id", inst.mc_version), inst.save())


def fake_install_mod(inst, slug, *a, **kw):
    if slug == "modernfix":
        raise RuntimeError("нет версии")
    installed_slugs.append(slug)
    return [slug]


real_install_mod = core.install_mod
core.install_mod = fake_install_mod

inst, failed = core.create_from_preset(by_id["optimization"])
check("пресет: версия подобрана под мод и загрузчик (не 1.21.4)", inst.mc_version == "1.21.1")
check("пресет: недоступный мод попадает в отчёт, остальные ставятся",
      failed == ["modernfix"] and installed_slugs == ["sodium", "lithium", "ferrite-core", "entityculling"])
low, _ = core.create_from_preset(by_id["lowend"])
opts = (low.dir / "options.txt").read_text()
check("«Слабый ПК»: настройки графики записаны", "renderDistance:6" in opts and "maxFps:60" in opts)
check("«Слабый ПК»: память не выше потолка", low.ram_mb <= core.max_game_ram_mb() and "G1GC" in low.jvm_args)
classic, _ = core.create_from_preset(by_id["classic-1122"])
check("классика 1.12.2 создаётся как есть", classic.mc_version == "1.12.2" and classic.loader == "Vanilla")

n_before = len(core.list_instances())
try:
    core.create_from_preset(by_id["optimization"], cancelled=lambda: True)
    check("отмена прерывает создание", False)
except core.Cancelled:
    check("отмена прерывает создание и удаляет недоделанный инстанс", len(core.list_instances()) == n_before)


def boom(inst, cb=None):
    raise RuntimeError("сеть упала")


core.install_instance = boom
try:
    core.create_from_preset(by_id["vanilla"])
except RuntimeError:
    check("ошибка установки не оставляет мусорный инстанс", len(core.list_instances()) == n_before)

# ===== установка по slug хранит настоящий id и не качает повторно
core.install_mod = real_install_mod
ver = {"id": "vid1", "version_number": "1.0", "project_id": "CANON", "dependencies": [],
       "files": [{"primary": True, "url": "u", "filename": "s.jar", "hashes": {"sha1": "a", "sha512": "b"}, "size": 1}]}
core._best_version = lambda pid, inst, kind="mod": ver
core._download = lambda url, dest: (dest.parent.mkdir(parents=True, exist_ok=True), dest.write_bytes(b"j"))
t = core.Instance("SlugTest", "1.21.1", "Fabric")
t.save()
core.install_mod(t, "sodium", "Sodium")
check("slug заменяется на настоящий id проекта", t.mods[0]["project_id"] == "CANON")
check("повторная установка той же версии ничего не качает", core.install_mod(t, "sodium", "Sodium") == [])

# ===== интерфейс
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
import theme  # noqa: E402
import widgets  # noqa: E402

for inst_ in core.list_instances():
    core.delete_instance(inst_)
QMessageBox.exec = lambda self: 0
qa = QApplication(sys.argv)
for name in theme.THEMES:
    qa.setStyleSheet(theme.build_style({"theme": name, "accent": "#3b82f6", "font_px": 14}))
import app  # noqa: E402

core.search_projects = lambda *a, **k: [{"project_id": "p1", "title": "Sodium", "author": "x", "downloads": 5,
                                         "description": "d", "icon_url": None}]
w = app.Main()
w.show()
check("первый запуск: онбординг и 6 пресетов", w.home.stack.currentIndex() == 0 and len(w.home.onb_presets.items) == 6)
check("в первом запуске нет карточек инстансов", len(w.home.grid.items) == 0)

w.nick_edits[0][0].setText("a!")
check("кривой ник: запуск блокируется, ошибка под полем", w.valid_nick() is None and "3–16" in w.nick_edits[0][1].text())
w.nick_edits[0][0].setText("Steve_01")
check("нормальный ник проходит", w.valid_nick() == "Steve_01" and w.nick_edits[0][1].text() == "")

core.Instance("Один", "1.21.1", "Fabric").save()
core.Instance("Два", "1.20.1", "Vanilla").save()
w.reload()
check("после создания: сетка карточек вместо онбординга", w.home.stack.currentIndex() == 1 and len(w.home.grid.items) == 2)
w.open_instance(w.find("Один"))
check("страница инстанса: 5 вкладок", w.inst_page.tabs.count() == 5)
check("пустой инстанс: дружелюбное пустое состояние", w.inst_page.c_stack.currentIndex() == 0)
check("настройки инстанса: память в пределах слайдера", w.inst_page.ram_spin.minimum() == 1024
      and w.inst_page.ram_spin.maximum() >= 2048)
w.open_catalog(w.find("Один"), "mod")
check("каталог: выбран инстанс и подставлены категории", w.catalog.current_inst().name == "Один"
      and len(w.catalog.cat_grid.items) == len(core.CATEGORIES["mod"]) + 1)
from PySide6.QtTest import QTest  # noqa: E402
for _ in range(30):
    QTest.qWait(100)
    if w.catalog.cards:
        break
check("каталог: рекомендации показаны без запроса", len(w.catalog.cards) == 1)

# долгая операция: прогресс, отмена, снятие блокировки
done = []
w.run_task(lambda t: (t.callbacks()["setMax"](10), t.callbacks()["setProgress"](3), "ok")[2],
           done.append, title="тест", progress=True)
for _ in range(30):
    QTest.qWait(100)
    if done:
        break
check("долгая операция завершается, панель прогресса скрывается", done == ["ok"] and w.heavy is None
      and not w.progress.isVisible())


def slow(t):
    while True:
        t.callbacks()["setStatus"]("x")
        QTest.qWait(10)


w.run_task(slow, title="отмена", progress=True)
QTest.qWait(100)
w.cancel_heavy()
for _ in range(30):
    QTest.qWait(100)
    if w.heavy is None:
        break
check("отмена останавливает операцию", w.heavy is None)
check("журнал по умолчанию свёрнут", widgets.LogDock().expanded is False)

print("\nВСЁ ОК" if ok else "\nЕСТЬ ОШИБКИ")
sys.exit(0 if ok else 1)
