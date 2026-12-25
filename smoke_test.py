"""Офлайн-проверка лаунчера (без сети и без запуска игры).
Запуск:  python smoke_test.py      (на Linux без экрана:  QT_QPA_PLATFORM=offscreen python smoke_test.py)
Данные пишутся во временную папку, настоящие инстансы не трогаются."""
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


# --- инстансы, моды, миры, экспорт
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

# --- окно
from PySide6.QtWidgets import QApplication  # noqa: E402
import app  # noqa: E402

qa = QApplication(sys.argv)
for theme in app.THEMES:
    qa.setStyleSheet(app.build_style({"theme": theme, "accent": "#3b82f6", "font_px": 14}))
w = app.Main()
w.show()
check("window builds, 7 tabs", w.tabs.count() == 7)
check("instance listed", [x.name for x in w.instances] == ["Renamed"])

print("\nВСЁ ОК" if ok else "\nЕСТЬ ОШИБКИ")
sys.exit(0 if ok else 1)
