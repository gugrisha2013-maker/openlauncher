"""Снимает скриншоты всех ключевых экранов на ТЕСТОВЫХ данных (сеть подменена заглушками).

    python make_screenshots.py [папка]        # по умолчанию ./screenshots

Это проверка вёрстки, а не работы с настоящим Modrinth: карточки каталога здесь
заполнены выдуманными данными, иконки проектов не загружаются (стоят буквы).
Данные пишутся во временную папку, настоящие инстансы не трогаются."""
import os
import subprocess
import sys
import tempfile
import time

if "--mode" in sys.argv:                       # дочерний процесс: папка вывода идёт последним аргументом
    OUT = os.path.abspath(sys.argv[-1])
else:
    OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "screenshots")


def run_mode(mode: str) -> None:
    env = dict(os.environ, HOME=tempfile.mkdtemp(), USERPROFILE=tempfile.mkdtemp(),
               QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    subprocess.run([sys.executable, __file__, "--mode", mode, OUT], env=env, check=True)


def fake_hits(kind):
    base = {
        "mod": [("Sodium", "jellysquid3", 84_500_000, "Современный движок отрисовки: заметно больше FPS и меньше микрофризов."),
                ("Lithium", "jellysquid3", 52_300_000, "Оптимизация игровой логики без изменения геймплея."),
                ("Fabric API", "modmuss50", 120_000_000, "Основная библиотека для большинства модов на Fabric."),
                ("FerriteCore", "malte0811", 38_000_000, "Уменьшает расход памяти модами."),
                ("Iris Shaders", "coderbot", 41_000_000, "Поддержка шейдерпаков, совместимая с Sodium."),
                ("Mod Menu", "Prospector", 61_000_000, "Список установленных модов и их настройки в меню игры.")],
        "resourcepack": [("Faithful 32x", "Faithful Team", 9_100_000, "Классический вид, вдвое подробнее."),
                         ("Fresh Animations", "FreshLX", 7_400_000, "Анимации существ в стиле ванили.")],
        "shader": [("Complementary Reimagined", "EminGT", 18_000_000, "Красивые шейдеры, которые идут и на слабых видеокартах."),
                   ("BSL Shaders", "capttatsu", 14_000_000, "Реалистичный свет и вода.")],
        "modpack": [("Fabulously Optimized", "robotkoer", 5_800_000, "Сборка для максимального FPS на Fabric."),
                    ("Better MC [FORGE]", "LunaPixelStudios", 4_100_000, "Большая сборка: приключения, постройки, мобы."),
                    ("Cobblemon Official Modpack", "Cobblemon", 2_900_000, "Покемоны в Minecraft, готовая сборка.")],
    }[kind]
    return [{"project_id": f"{kind}{i}", "title": t, "author": a, "downloads": d, "description": desc,
             "icon_url": None} for i, (t, a, d, desc) in enumerate(base)]


def snap(w, name, ms=450):
    from PySide6.QtTest import QTest
    QTest.qWait(ms)
    w.grab().save(os.path.join(OUT, name))
    print("  ", name)


def build_full_state(core):
    """Три инстанса с модами, мирами, логами и скриншотами."""
    from PySide6.QtGui import QColor, QImage

    def mk(name, mc, loader, mods=(), played=0, ram=4096):
        i = core.Instance(name, mc, loader, ram_mb=ram, play_seconds=played, version_id=mc)
        i.save()
        for n, (pid, title, ver) in enumerate(mods):
            f = f"{title.lower().replace(' ', '-')}-{ver}.jar"
            core.kind_dir(i, "mod").mkdir(parents=True, exist_ok=True)
            (core.kind_dir(i, "mod") / f).write_bytes(b"x" * 5000)
            i.mods.append({"project_id": pid, "title": title, "filename": f, "version": ver,
                           "version_id": "v1", "kind": "mod"})
        i.save()
        return i

    opt = mk("Оптимизация", "1.21.1", "Fabric", [("mod0", "Sodium", "0.6.0"), ("mod1", "Lithium", "0.14.0"),
                                                  ("mod3", "FerriteCore", "7.0.0"), ("modx", "Entity Culling", "1.7.4"),
                                                  ("mody", "ModernFix", "5.19.0")], played=3 * 3600 + 25 * 60)
    mk("Сервер с друзьями", "1.21.1", "NeoForge", [("m1", "JEI", "19.2")], played=12 * 3600, ram=6144)
    mk("Классика 1.12.2", "1.12.2", "Vanilla", played=40 * 60, ram=2048)
    # у «Оптимизации» есть миры, бэкап, логи и скриншоты, ещё один мод вручную
    (opt.dir / "saves" / "Мой мир" / "region").mkdir(parents=True)
    (opt.dir / "saves" / "Мой мир" / "level.dat").write_bytes(b"x" * 4000)
    (opt.dir / "saves" / "Мой мир" / "region" / "r.0.0.mca").write_bytes(b"y" * 3_400_000)
    (opt.dir / "saves" / "Творческий").mkdir()
    (opt.dir / "saves" / "Творческий" / "level.dat").write_bytes(b"x" * 9000)
    core.backup_worlds(opt)
    (core.kind_dir(opt, "mod") / "custom-mod.jar").write_bytes(b"m")
    (opt.dir / "screenshots").mkdir()
    for n in range(6):
        img = QImage(960, 540, QImage.Format_RGB32)
        img.fill(QColor.fromHsv(n * 55, 150, 190))
        img.save(str(opt.dir / "screenshots" / f"2026-12-2{n}_21.14.0{n}.png"))
    (opt.dir / "logs").mkdir()
    (opt.dir / "logs" / "latest.log").write_text(
        "".join(f"[21:14:{n:02d}] [main/INFO]: Loading Minecraft 1.21.1 with Fabric Loader 0.16.5\n" for n in range(12)))
    return opt


def mode_main(mode: str) -> None:
    os.makedirs(OUT, exist_ok=True)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from PySide6.QtWidgets import QApplication, QMessageBox
    import core
    import theme

    core.search_projects = lambda q, inst=None, kind="mod", limit=30, sort="relevance", category=None, offset=0: fake_hits(kind)
    core.check_updates = lambda inst: [m for m in inst.mods if m["title"] in ("Lithium", "FerriteCore")]
    QMessageBox.exec = lambda self: 0

    qa = QApplication(sys.argv)
    qa.setWindowIcon(theme.make_app_icon())
    qa.setStyleSheet(theme.build_style(core.load_config()))
    import app
    prefix = "a_" if mode == "fresh" else "b_"

    if mode == "fresh":
        w = app.Main()
        w.resize(1160, 760)
        w.show()
        snap(w, "01_первый_запуск_онбординг.png")
        w.nick_edits[1][0].setText("")
        w._nick_edited(w.nick_edits[1][0], "a!")
        snap(w, "02_онбординг_ошибка_ника.png", 100)
        w.nick_edits[1][0].setText("Player")
        w._nick_edited(w.nick_edits[1][0], "Player")
        w.open_catalog(None, "mod")
        snap(w, "03_каталог_без_инстансов.png")
        w.open_catalog(None, "modpack")
        snap(w, "04_каталог_популярные_сборки_без_инстансов.png")
        w.go_home()
        w.progress.begin("Создаю «Оптимизация»")
        w.progress.set_stage("Скачиваю библиотеки")
        w.progress.set_progress(37, 100)
        w.dock.expand()
        for ln in ("Подбираю версию игры…", "Download Libraries", "Ставлю мод: sodium"):
            w.dock.append(ln)
        w.dock.say("Скачиваю библиотеки")
        snap(w, "05_установка_прогресс_и_журнал.png")
        w.progress.finish()
        # пустые состояния страницы инстанса
        core.Instance("Пустой", "1.21.1", "Fabric").save()
        w.reload()
        w.open_instance(w.find("Пустой"))
        for i, nm in enumerate(("контент", "миры", "скриншоты", "логи")):
            w.inst_page.tabs.setCurrentIndex(i)
            snap(w, f"06_{i}_пустое_состояние_{nm}.png", 250)
        return

    opt = build_full_state(core)
    w = app.Main()
    w.resize(1160, 760)
    w.show()
    snap(w, "10_главная_с_инстансами.png")
    w.resize(980, 640)
    snap(w, "11_главная_минимальное_окно.png")
    w.resize(1160, 760)
    w.open_instance(w.find("Оптимизация"))
    w.inst_page.updates = {"mod1", "mod3"}
    w.inst_page.refresh_content()
    snap(w, "12_инстанс_контент_с_обновлениями.png")
    for i, nm in ((1, "миры_и_бэкапы"), (2, "скриншоты"), (3, "логи"), (4, "настройки")):
        w.inst_page.tabs.setCurrentIndex(i)
        snap(w, f"13_{i}_инстанс_{nm}.png", 350)
    w.resize(980, 640)
    snap(w, "14_настройки_минимальное_окно.png")
    w.resize(1160, 760)
    w.open_catalog(w.find("Оптимизация"), "mod")
    snap(w, "15_каталог_рекомендации_моды.png")
    w.catalog.set_kind("shader")
    snap(w, "16_каталог_шейдеры.png")
    w.catalog.set_kind("modpack")
    snap(w, "17_каталог_популярные_сборки.png")
    w.cfg.update(theme="light", accent="#3b82f6")
    w.apply_theme()
    w.go_home()
    snap(w, "18_светлая_тема_главная.png")
    w.cfg.update(theme="amoled", accent="#8b5cf6", font_px=16)
    w.apply_theme()
    w.open_instance(w.find("Оптимизация"))
    w.inst_page.tabs.setCurrentIndex(0)
    snap(w, "19_amoled_крупный_шрифт.png")


if __name__ == "__main__":
    if "--mode" in sys.argv:
        mode_main(sys.argv[sys.argv.index("--mode") + 1])
    else:
        t = time.time()
        for m in ("fresh", "full"):
            run_mode(m)
        print(f"Готово за {time.time() - t:.0f} с: {OUT}")
