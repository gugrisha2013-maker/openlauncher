"""Нагрузочный тест каталога: быстрое переключение типов и категорий, медленные иконки, битые ответы API,
ломающиеся карточки. Раньше такой сценарий убивал программу («QThread: Destroyed while thread is still running»).
Запуск: python stress_catalog.py [раундов]. Код выхода 0 = программа выжила. Сеть подменена заглушками."""
import os
import random
import sys
import tempfile
import time
import traceback

os.environ["HOME"] = os.environ["USERPROFILE"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app  # noqa: E402
import core  # noqa: E402
import theme  # noqa: E402
import widgets  # noqa: E402

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 40
errors = []
sys.excepthook = lambda t, e, tb: errors.append("".join(traceback.format_exception(t, e, tb)))
random.seed(7)


def dirty(n):
    out = []
    for i in range(n):
        h = {"project_id": f"p{i}", "title": random.choice(["Pack", "Приключение ✦", "", "A" * 200]) + str(i),
             "author": random.choice(["a", None, ""]), "downloads": random.choice([10, None, 0, 5_000_000_000]),
             "description": random.choice(["d", None, "", "x" * 3000]),
             "icon_url": random.choice([None, "", f"https://x/{i}.png"])}
        if random.random() < .2:
            h.pop("title")
        if random.random() < .1:
            h.pop("project_id")
        out.append(h)
    return out


def search(q, inst=None, kind="mod", limit=30, sort="relevance", category=None, offset=0):
    time.sleep(random.random() * .2)
    r = random.random()
    if r < .15:
        raise core.requests.exceptions.ConnectionError("down")
    if r < .25:
        return []
    if r < .30:
        return core.sanitize_hits(None)               # битый ответ: BadResponse
    if r < .35:
        raise ValueError("битый json")
    raw = dirty(12)
    return raw if random.random() < .4 else core.sanitize_hits(raw)   # иногда в обход очистки


core.search_projects = search
core.fetch_bytes = lambda url, limit=0: (time.sleep(random.random() * .3), random.choice([b"junk", b"", b"\x89PNG"]))[1]

qa = QApplication(sys.argv)
qa.setStyleSheet(theme.build_style(core.load_config()))
core.Instance("A", "1.21.1", "Fabric").save()
w = app.Main()
w.show()
cat = w.catalog
for _ in range(ROUNDS):
    kind = random.choice(["mod", "resourcepack", "shader", "modpack"])
    cat.set_kind(kind)
    for _ in range(random.randint(1, 4)):
        cat._set_category(random.choice([k for k, _ in core.CATEGORIES[kind]] + [None]))
        QTest.qWait(random.randint(5, 120))
QTest.qWait(1500)
widgets.shutdown_threads()
print(f"исключений, дошедших до хука: {len(errors)}; живых потоков: {len(widgets._LIVE)}")
sys.exit(0 if not widgets._LIVE else 1)
