"""Проверяет встроенные пресеты по настоящему Modrinth API: существует ли каждый мод и под какие версии он есть.

    python verify_presets.py            # все пресеты и все их загрузчики
    python verify_presets.py optimization

Нужен интернет. Для каждого пресета и загрузчика печатает версию игры, под которую собирается больше всего модов,
и список того, чего там нет. Опечатки в слагах видно сразу («проекта не существует»); правьте их в presets/*.json."""
import sys

import core


def main(only=None):
    bad = 0
    for p in core.load_presets():
        if only and p["id"] != only and only not in p.get("name", "").lower():
            continue
        for loader in core.preset_loaders(p):
            entries = core.preset_entries(p, loader)
            print(f"\n== {p['name']} / {loader}: {len(entries)} позиций")
            if not entries:
                print("   (без модов)")
                continue
            cov = core.preset_coverage(p, loader)
            for e in entries:
                if not any(s in cov for s in [e["slug"], *e["alt"]]):
                    print(f"   ! проекта не существует: {e['slug']} (alt: {e['alt']})")
                    bad += 1
            mc = core.resolve_preset_version(p, loader, cov)
            res = core.check_preset(p, mc, loader, cov)
            print(f"   лучшая версия: {mc}: подходит {len(res['found'])} из {len(entries)}")
            for e in res["missing"]:
                print(f"   - нет под {mc}: {e['slug']}")
    print("\nПроблемных слагов:", bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
