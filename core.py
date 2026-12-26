"""Логика лаунчера: инстансы, установка игры и загрузчиков, моды Modrinth, запуск."""
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from dataclasses import dataclass, field, asdict
from pathlib import Path

import minecraft_launcher_lib as mll
import requests

APP_NAME = "OpenLauncher"
UA = f"{APP_NAME}/0.1 (personal project)"

DATA_DIR = Path.home() / ".openlauncher"
MC_DIR = DATA_DIR / "minecraft"          # общие версии, библиотеки, ассеты
INST_DIR = DATA_DIR / "instances"        # у каждого инстанса свои моды и настройки
CONFIG = DATA_DIR / "config.json"

LOADERS = ["Vanilla", "Fabric", "Quilt", "Forge", "NeoForge"]
_LOADER_IDS = {"Fabric": "fabric", "Quilt": "quilt", "Forge": "forge", "NeoForge": "neoforge"}

class Cancelled(Exception):
    """Пользователь отменил операцию."""


def resource_path(rel: str) -> Path:
    """Путь к файлу проекта; работает и из PyInstaller-сборки."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / rel


def friendly_error(e: BaseException) -> str:
    """Короткое объяснение ошибки человеческим языком (подробности остаются в логе)."""
    if isinstance(e, Cancelled):
        return "Отменено"
    if isinstance(e, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
        return "Нет связи с сервером. Проверьте интернет и повторите."
    if isinstance(e, requests.exceptions.HTTPError):
        code = getattr(e.response, "status_code", "?")
        if code == 429:
            return "Сервер просит подождать. Повторите через минуту."
        if code == 404:
            return "Это не найдено на сервере (ошибка 404)."
        return f"Сервер ответил ошибкой {code}. Попробуйте позже."
    if isinstance(e, PermissionError):
        return "Нет доступа к файлу. Закройте игру и проверьте, что антивирус не блокирует папку лаунчера."
    if isinstance(e, OSError) and getattr(e, "errno", None) == 28:
        return "Не хватает места на диске."
    name, text = type(e).__name__, str(e)
    if name in ("VersionNotFound", "UnsupportedVersion"):
        return "Такая версия игры или загрузчика не найдена."
    if isinstance(e, FileNotFoundError) and "java" in text.lower():
        return "Не найдена Java. Очистите поле «Java» в настройках инстанса: лаунчер скачает её сам."
    return text or name


def total_ram_mb() -> int:
    try:
        if sys.platform == "win32":
            import ctypes

            class _MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = _MS()
            st.dwLength = ctypes.sizeof(_MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return int(st.ullTotalPhys // 1048576)
        if sys.platform == "darwin":
            return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]).strip()) // 1048576
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal"):
                    return int(line.split()[1]) // 1024
    except Exception:
        pass
    return 8192


def max_game_ram_mb() -> int:
    """Потолок для игры: 75% памяти компьютера, кратно 512 МБ."""
    return max(1024, int(total_ram_mb() * 0.75) // 512 * 512)


def recommended_ram(loader: str = "Vanilla", mod_count: int = 0) -> int:
    base = 2048 if loader == "Vanilla" and mod_count == 0 else (4096 if mod_count <= 60 else 6144)
    return max(1024, min(base, max_game_ram_mb()))


for _d in (MC_DIR, INST_DIR):
    _d.mkdir(parents=True, exist_ok=True)

API = "https://api.modrinth.com/v2"
_http = requests.Session()
_http.headers["User-Agent"] = UA


# ---------- конфиг и аккаунт ----------
DEFAULTS = {
    "nick": "Player", "last_instance": "",
    "theme": "dark", "accent": "#2fa36b", "font_px": 13,
    "default_ram": 4096, "global_jvm": "", "launch_action": "nothing",
    "check_updates_on_open": False, "show_snapshots": False,
}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG.read_text("utf-8")))
    except Exception:
        pass
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")


def offline_uuid(name: str) -> str:
    """Тот же UUID, что считает сама игра для офлайн-ника."""
    h = bytearray(hashlib.md5(f"OfflinePlayer:{name}".encode()).digest())
    h[6] = (h[6] & 0x0F) | 0x30
    h[8] = (h[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(h)))


# ---------- инстансы ----------
def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "instance"


@dataclass
class Instance:
    name: str
    mc_version: str
    loader: str = "Vanilla"
    version_id: str = ""          # заполняется после установки
    ram_mb: int = 4096
    jvm_args: str = ""
    mods: list = field(default_factory=list)  # [{project_id, title, filename, version, version_id, kind}]
    java_path: str = ""           # пусто = Java подберёт лаунчер
    width: int = 0                # 0 = размер окна по умолчанию
    height: int = 0
    server: str = ""              # host[:port] — сразу заходить на сервер при запуске
    last_played: float = 0.0
    play_seconds: int = 0
    icon: str = ""                # имя файла иконки внутри папки инстанса

    @property
    def dir(self) -> Path:
        return INST_DIR / _safe(self.name)

    @property
    def mods_dir(self) -> Path:
        return self.dir / "mods"

    @property
    def installed(self) -> bool:
        return bool(self.version_id) and (MC_DIR / "versions" / self.version_id).exists()

    def save(self) -> None:
        self.mods_dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "instance.json").write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2), "utf-8")


def list_instances() -> list[Instance]:
    out = []
    for p in sorted(INST_DIR.glob("*/instance.json")):
        try:
            out.append(Instance(**json.loads(p.read_text("utf-8"))))
        except Exception:
            pass
    return sorted(out, key=lambda i: (-i.last_played, i.name.lower()))


def delete_instance(inst: Instance) -> None:
    shutil.rmtree(inst.dir, ignore_errors=True)


def rename_instance(inst: Instance, new_name: str) -> Instance:
    new_name = new_name.strip()
    if not new_name or new_name == inst.name:
        return inst
    old_dir = inst.dir
    if _safe(new_name) != _safe(inst.name):
        new_name = unique_name(new_name)
    inst.name = new_name
    if inst.dir != old_dir:
        old_dir.rename(inst.dir)
    inst.save()
    return inst


def list_logs(inst: Instance) -> list[Path]:
    out = []
    latest = inst.dir / "logs" / "latest.log"
    if latest.exists():
        out.append(latest)
    crashes = inst.dir / "crash-reports"
    if crashes.is_dir():
        out += sorted(crashes.glob("*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]
    debug = inst.dir / "logs" / "debug.log"
    if debug.exists():
        out.append(debug)
    return out


def read_tail(path: Path, limit: int = 300_000) -> str:
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - limit))
        return f.read().decode("utf-8", "replace")


def list_screenshots(inst: Instance, limit: int = 40) -> list[Path]:
    d = inst.dir / "screenshots"
    if not d.is_dir():
        return []
    return sorted(d.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]


def get_news(limit: int = 20) -> list[dict]:
    entries = mll.news.get_minecraft_news()["entries"]
    entries.sort(key=lambda e: e["date"], reverse=True)
    return [{"title": e["title"], "text": e["text"], "date": e["date"][:10],
             "category": e["category"], "link": e["readMoreLink"]} for e in entries[:limit]]


# ---------- версии ----------
def minecraft_versions(snapshots: bool = False) -> list[str]:
    return [v["id"] for v in mll.utils.get_version_list()
            if snapshots or v["type"] == "release"]


def loader_supports(loader: str, mc: str) -> bool:
    if loader == "Vanilla":
        return True
    return mll.mod_loader.get_mod_loader(_LOADER_IDS[loader]).is_minecraft_version_supported(mc)


# ---------- установка игры ----------

def _bundled_java(mc_version: str) -> str | None:
    """Java, которую install_minecraft_version уже скачал в MC_DIR/runtime.
    Установщикам загрузчиков нужна именно она: системной Java на машине может не быть,
    а mod_loader.install по умолчанию зовёт просто "java" из PATH."""
    try:
        info = mll.runtime.get_version_runtime_information(mc_version, str(MC_DIR))
    except Exception:
        return None
    if not info:
        return None
    return mll.runtime.get_executable_path(info["name"], str(MC_DIR))


def _install_loader(loader_id: str, mc_version: str, loader_version: str | None = None,
                    callback: dict | None = None, java: str | None = None) -> str:
    try:
        return mll.mod_loader.get_mod_loader(loader_id).install(
            mc_version, str(MC_DIR), loader_version=loader_version,
            callback=callback, java=java)
    except subprocess.CalledProcessError as e:
        # иначе пользователь видит только "returned non-zero exit status 1" без причины
        out = e.output or e.stderr or b""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        raise RuntimeError(f"Установщик {loader_id} завершился с кодом {e.returncode}:\n"
                           + "\n".join(out.splitlines()[-15:])) from e


def install_instance(inst: Instance, callback: dict | None = None) -> None:
    mll.install.install_minecraft_version(inst.mc_version, str(MC_DIR), callback=callback)
    if inst.loader == "Vanilla":
        inst.version_id = inst.mc_version
    else:
        java = inst.java_path or _bundled_java(inst.mc_version)
        inst.version_id = _install_loader(_LOADER_IDS[inst.loader], inst.mc_version,
                                          callback=callback, java=java)
    inst.save()


def launch(inst: Instance, nick: str) -> subprocess.Popen:
    opts = {
        "username": nick,
        "uuid": offline_uuid(nick),
        "token": "0",
        "gameDirectory": str(inst.dir),
        "launcherName": APP_NAME,
        "launcherVersion": "0.1",
        "jvmArguments": [f"-Xmx{inst.ram_mb}M", "-Xms512M",
                         *shlex.split(load_config().get("global_jvm", "")), *shlex.split(inst.jvm_args)],
    }
    if inst.java_path:
        opts["executablePath"] = inst.java_path
    if inst.width and inst.height:
        opts.update(customResolution=True, resolutionWidth=str(inst.width),
                    resolutionHeight=str(inst.height))
    if inst.server:
        host, _, port = inst.server.partition(":")
        # С 1.20 автозаход делается только через --quickPlayMultiplayer;
        # старые --server/--port игра больше не понимает. До 1.20 — наоборот.
        m = re.match(r"(\d+)\.(\d+)", inst.mc_version)
        if m and (int(m.group(1)), int(m.group(2))) >= (1, 20):
            opts["quickPlayMultiplayer"] = inst.server
        else:
            opts.update(server=host, port=port or "25565")
    cmd = mll.command.get_minecraft_command(inst.version_id, str(MC_DIR), opts)
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.Popen(cmd, cwd=inst.dir, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace",
                            creationflags=flags)


# ---------- моды, ресурспаки, шейдеры, сборки (Modrinth API v2, ключ не нужен) ----------
KINDS = {"mod": ("mods", "Мод"), "resourcepack": ("resourcepacks", "Ресурспак"),
         "shader": ("shaderpacks", "Шейдер")}


def kind_dir(inst: Instance, kind: str) -> Path:
    return inst.dir / KINDS[kind][0]


def search_projects(query: str, inst: Instance | None = None, kind: str = "mod",
                    limit: int = 30, sort: str = "relevance", category: str | None = None,
                    offset: int = 0) -> list[dict]:
    """kind: mod | resourcepack | shader | modpack."""
    facets = [[f"project_type:{kind}"]]
    if inst and kind != "modpack":
        facets.append([f"versions:{inst.mc_version}"])
        if kind == "mod" and inst.loader != "Vanilla":
            facets.append([f"categories:{inst.loader.lower()}"])
    if category:
        facets.append([f"categories:{category}"])
    r = _http.get(f"{API}/search", timeout=20, params={
        "query": query, "limit": limit, "index": sort, "offset": offset,
        "facets": json.dumps(facets)})
    r.raise_for_status()
    return r.json()["hits"]


def _version_params(inst: Instance, kind: str) -> dict:
    params = {"game_versions": json.dumps([inst.mc_version])}
    if kind == "mod" and inst.loader != "Vanilla":
        loaders = [inst.loader.lower()]
        if inst.loader == "Quilt":
            loaders.append("fabric")  # Quilt запускает моды Fabric
        params["loaders"] = json.dumps(loaders)
    return params


def list_versions(project_id: str, inst: Instance, kind: str = "mod") -> list[dict]:
    """Все подходящие под инстанс версии проекта, новые первыми."""
    r = _http.get(f"{API}/project/{project_id}/version", params=_version_params(inst, kind), timeout=20)
    r.raise_for_status()
    return r.json()


def _best_version(project_id: str, inst: Instance, kind: str = "mod") -> dict | None:
    versions = list_versions(project_id, inst, kind)
    pool = [v for v in versions if v["version_type"] == "release"] or versions
    return pool[0] if pool else None


def fetch_bytes(url: str, limit: int = 2_000_000) -> bytes:
    r = _http.get(url, timeout=15)
    r.raise_for_status()
    if len(r.content) > limit:
        raise ValueError("слишком большой файл")
    return r.content


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _http.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)


def _entry_kind(m: dict) -> str:
    return m.get("kind", "mod")


def install_mod(inst: Instance, project_id: str, title: str = "", kind: str = "mod",
                with_deps: bool = True, version_id: str | None = None,
                _seen: set | None = None) -> list[str]:
    """Ставит мод/ресурспак/шейдер (моды ещё и с обязательными зависимостями).
    Возвращает названия реально скачанного; пустой список = уже актуально."""
    seen = _seen if _seen is not None else set()
    if project_id in seen:
        return []
    seen.add(project_id)

    if version_id:
        r = _http.get(f"{API}/version/{version_id}", timeout=20)
        r.raise_for_status()
        ver = r.json()
    else:
        ver = _best_version(project_id, inst, kind)
    if not ver:
        raise RuntimeError(f"Нет подходящей версии для {inst.mc_version}"
                           + (f" / {inst.loader}" if kind == "mod" else ""))
    f = next((x for x in ver["files"] if x.get("primary")), ver["files"][0])
    canon = ver.get("project_id") or project_id      # по slug ставим, а храним настоящий id
    if canon != project_id:
        if canon in seen:
            return []
        seen.add(canon)
        project_id = canon

    old = next((m for m in inst.mods if m["project_id"] == project_id), None)
    if old and old.get("version_id") == ver["id"] \
            and _path(inst, _entry_kind(old), old["filename"]).exists():
        return []

    if not title:
        title = _http.get(f"{API}/project/{project_id}", timeout=20).json().get("title", project_id)

    done = []
    if with_deps and kind == "mod":
        for dep in ver.get("dependencies", []):
            if dep["dependency_type"] == "required" and dep.get("project_id"):
                try:
                    done += install_mod(inst, dep["project_id"], _seen=seen)
                except RuntimeError:
                    pass  # зависимость может быть встроенной или недоступной

    _download(f["url"], kind_dir(inst, kind) / f["filename"])
    if old and old["filename"] != f["filename"]:
        _path(inst, _entry_kind(old), old["filename"]).unlink(missing_ok=True)
    inst.mods = [m for m in inst.mods if m["project_id"] != project_id]
    inst.mods.append({"project_id": project_id, "title": title, "filename": f["filename"],
                      "version": ver["version_number"], "version_id": ver["id"], "kind": kind,
                      "url": f["url"], "sha1": f.get("hashes", {}).get("sha1"),
                      "sha512": f.get("hashes", {}).get("sha512"), "size": f.get("size")})
    inst.save()
    return done + [title]


def remove_entry(inst: Instance, kind: str, filename: str) -> None:
    _path(inst, kind, filename).unlink(missing_ok=True)
    inst.mods = [m for m in inst.mods
                 if not (m["filename"] == filename and _entry_kind(m) == kind)]
    inst.save()


def _path(inst: Instance, kind: str, filename: str) -> Path:
    """Путь к файлу; если он выключен (.disabled), то к выключенному."""
    p = kind_dir(inst, kind) / filename
    off = p.with_name(p.name + ".disabled")
    return off if (not p.exists() and off.exists()) else p


def toggle_entry(inst: Instance, kind: str, filename: str) -> bool:
    """Включает/выключает мод переименованием в .disabled. Возвращает новое состояние (включён?)."""
    p = kind_dir(inst, kind) / filename
    off = p.with_name(p.name + ".disabled")
    if p.exists():
        p.rename(off)
        return False
    if off.exists():
        off.rename(p)
    return True


def list_installed(inst: Instance) -> list[dict]:
    """Всё установленное: то, что поставил лаунчер, плюс файлы из сборок и ручные."""
    out = []
    for m in inst.mods:
        k = _entry_kind(m)
        out.append({**m, "kind": k, "tracked": True,
                    "enabled": _path(inst, k, m["filename"]).suffix != ".disabled"})
    tracked = {(m["kind"], m["filename"]) for m in out}
    for kind, (folder, _) in KINDS.items():
        d = inst.dir / folder
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            enabled = p.suffix != ".disabled"
            name = p.name if enabled else p.stem
            if p.is_file() and name.endswith((".jar", ".zip")) and (kind, name) not in tracked:
                out.append({"project_id": None, "title": name, "filename": name, "version": "",
                            "kind": kind, "tracked": False, "enabled": enabled})
    return out


def check_updates(inst: Instance) -> list[dict]:
    found = []
    for m in inst.mods:
        try:
            ver = _best_version(m["project_id"], inst, _entry_kind(m))
        except requests.RequestException:
            continue
        if ver and ver["id"] != m.get("version_id"):
            found.append(m)
    return found


def update_all(inst: Instance, entries: list[dict]) -> list[str]:
    names = []
    try:
        backup_worlds(inst)  # страховка перед массовым обновлением
    except Exception:
        pass
    for m in list(entries):
        names += install_mod(inst, m["project_id"], m["title"], _entry_kind(m), with_deps=False)
    return names


CATEGORIES = {
    "mod": [("optimization", "Оптимизация"), ("utility", "Утилиты и интерфейс"),
            ("worldgen", "Генерация мира"), ("technology", "Технологии"), ("magic", "Магия"),
            ("adventure", "Приключения"), ("decoration", "Декор"), ("library", "Библиотеки")],
    "resourcepack": [("vanilla-like", "Как в ванили"), ("realistic", "Реалистичные"),
                     ("simplistic", "Простые"), ("fantasy", "Фэнтези")],
    "shader": [("vanilla-like", "Ванильные"), ("semi-realistic", "Полуреалистичные"),
               ("realistic", "Реалистичные"), ("fantasy", "Фэнтези"), ("cartoon", "Мультяшные")],
    "modpack": [("adventure", "Приключения"), ("technology", "Технологии"), ("magic", "Магия"),
                ("lightweight", "Лёгкие"), ("multiplayer", "Мультиплеер")],
}
SORTS = [("downloads", "Популярные"), ("relevance", "Релевантные"),
         ("updated", "Недавно обновлённые"), ("newest", "Новые")]


# ---------- встроенные пресеты (presets/*.json) ----------
# Страховка: те же пресеты внутри кода, если папка presets не попала в сборку
_BUILTIN_PRESETS = [{'order': 1, 'id': 'vanilla', 'name': 'Ваниль', 'desc': 'Чистый Minecraft последней релизной версии, без модов. Самый простой старт.', 'mc_version': 'latest', 'loader': 'Vanilla', 'mods': [], 'ram_mb': 2048, 'tags': ['Без модов']}, {'order': 2, 'id': 'optimization', 'name': 'Оптимизация', 'desc': 'Fabric + Sodium, Lithium, FerriteCore, EntityCulling и ModernFix. Больше FPS без изменения геймплея.', 'mc_version': 'latest', 'loader': 'Fabric', 'mods': ['sodium', 'lithium', 'ferrite-core', 'entityculling', 'modernfix'], 'ram_mb': 4096, 'tags': ['Рекомендуем', 'Больше FPS']}, {'order': 3, 'id': 'neoforge', 'name': 'NeoForge', 'desc': 'Чистый NeoForge под новейшую поддерживаемую версию игры. Основа для больших модов.', 'mc_version': 'latest', 'loader': 'NeoForge', 'mods': [], 'ram_mb': 4096, 'tags': ['Для модов']}, {'order': 4, 'id': 'lowend', 'name': 'Для слабого ПК', 'desc': 'Fabric + Sodium и Lithium, дальность прорисовки 6 чанков, без теней и частиц, лимит 60 FPS, экономная память.', 'mc_version': 'latest', 'loader': 'Fabric', 'mods': ['sodium', 'lithium'], 'ram_mb': 2048, 'jvm_args': '-XX:+UseG1GC -XX:MaxGCPauseMillis=100', 'options': {'renderDistance': 6, 'simulationDistance': 5, 'graphicsMode': 0, 'fancyGraphics': 'false', 'particles': 2, 'maxFps': 60, 'entityDistanceScaling': 0.5, 'biomeBlendRadius': 0, 'ao': 'false', 'entityShadows': 'false', 'mipmapLevels': 0}, 'tags': ['Мало памяти', 'Больше FPS']}, {'order': 5, 'id': 'classic-1122', 'name': 'Классика 1.12.2', 'desc': 'Ванильная 1.12.2, версия многих старых сборок и серверов. Java 8 подберётся сама.', 'mc_version': '1.12.2', 'loader': 'Vanilla', 'mods': [], 'ram_mb': 2048, 'tags': ['Старая версия']}, {'order': 6, 'id': 'classic-1165', 'name': 'Классика 1.16.5', 'desc': 'Ванильная 1.16.5, любимая версия для модов и серверов. Подходящая Java подберётся сама.', 'mc_version': '1.16.5', 'loader': 'Vanilla', 'mods': [], 'ram_mb': 3072, 'tags': ['Старая версия']}]


def load_presets() -> list[dict]:
    out = []
    for p in sorted(resource_path("presets").glob("*.json")):
        try:
            out.append(json.loads(p.read_text("utf-8")))
        except Exception:
            pass
    if not out:
        out = [dict(p) for p in _BUILTIN_PRESETS]
    return sorted(out, key=lambda x: x.get("order", 99))


def resolve_preset_version(preset: dict) -> str:
    """'latest' превращается в самую новую версию, под которую есть и загрузчик, и главный мод пресета."""
    want = preset.get("mc_version", "latest")
    if want != "latest":
        return want
    releases = minecraft_versions(False)          # новые первыми
    loader = preset.get("loader", "Vanilla")
    anchor = (preset.get("mods") or [None])[0]
    if anchor:
        try:
            pr = _http.get(f"{API}/project/{anchor}", timeout=20).json()
            supported = set(pr.get("game_versions", []))
            for v in releases:
                if v in supported and loader_supports(loader, v):
                    return v
        except Exception:
            pass
    for v in releases:
        try:
            if loader_supports(loader, v):
                return v
        except Exception:
            break
    return releases[0]


def write_options(inst: Instance, opts: dict) -> None:
    p = inst.dir / "options.txt"
    if not p.exists():                            # настройки игрока не затираем
        p.write_text("".join(f"{k}:{v}\n" for k, v in opts.items()), "utf-8")


def create_from_preset(preset: dict, callback: dict | None = None, status=None,
                       cancelled=None) -> tuple["Instance", list[str]]:
    """Создаёт инстанс по пресету: версия, загрузчик, игра, моды. Возвращает (инстанс, не_поставились)."""
    status = status or (lambda s: None)
    cancelled = cancelled or (lambda: False)
    status("Подбираю версию игры…")
    mc = resolve_preset_version(preset)
    loader = preset.get("loader", "Vanilla")
    ram = min(preset.get("ram_mb") or recommended_ram(loader, len(preset.get("mods", []))),
              max_game_ram_mb())
    inst = Instance(unique_name(preset["name"]), mc, loader, ram_mb=ram,
                    jvm_args=preset.get("jvm_args", ""))
    inst.save()
    failed: list[str] = []
    try:
        install_instance(inst, callback)
        if preset.get("options"):
            write_options(inst, preset["options"])
        for slug in preset.get("mods", []):
            if cancelled():
                raise Cancelled()
            status(f"Ставлю мод: {slug}")
            try:
                install_mod(inst, slug)
            except Cancelled:
                raise
            except Exception:
                failed.append(slug)
    except BaseException:
        delete_instance(inst)                     # не оставляем недоделанный инстанс
        raise
    return inst, failed


# ---------- сборки Modrinth (.mrpack) ----------
def unique_name(name: str) -> str:
    n, i = name, 2
    while (INST_DIR / _safe(n)).exists():
        n, i = f"{name} ({i})", i + 1
    return n


def import_mrpack(path: str, name: str | None = None, callback: dict | None = None) -> Instance:
    info = mll.mrpack.get_mrpack_information(path)
    inst = Instance(unique_name(name or info["name"]), info["minecraftVersion"])
    inst.dir.mkdir(parents=True, exist_ok=True)
    # Зависимости (игру и загрузчик) ставим сами, а не через install_mrpack:
    # он зовёт установщик загрузчика без java=, и без системной Java всё падает.
    mll.mrpack.install_mrpack(path, str(MC_DIR), modpack_directory=str(inst.dir), callback=callback,
                              mrpack_install_options={"skipDependenciesInstall": True})
    with zipfile.ZipFile(path) as z:
        deps = json.loads(z.read("modrinth.index.json")).get("dependencies", {})
    mll.install.install_minecraft_version(inst.mc_version, str(MC_DIR), callback=callback)
    java = _bundled_java(inst.mc_version)
    for key, loader_id in (("forge", "forge"), ("neoforge", "neoforge"),
                           ("fabric-loader", "fabric"), ("quilt-loader", "quilt")):
        if key in deps:
            _install_loader(loader_id, inst.mc_version, loader_version=deps[key],
                            callback=callback, java=java)
    inst.version_id = mll.mrpack.get_mrpack_launch_version(path)
    vid = inst.version_id.lower()
    inst.loader = next((l for k, l in (("neoforge", "NeoForge"), ("quilt", "Quilt"),
                                       ("fabric", "Fabric"), ("forge", "Forge")) if k in vid), "Vanilla")
    inst.save()
    return inst


def install_modpack(project_id: str, title: str, callback: dict | None = None) -> Instance:
    r = _http.get(f"{API}/project/{project_id}/version", timeout=20)
    r.raise_for_status()
    versions = r.json()
    if not versions:
        raise RuntimeError("У сборки нет версий")
    ver = next((v for v in versions if v["version_type"] == "release"), versions[0])
    f = next((x for x in ver["files"] if x["filename"].endswith(".mrpack")), None)
    if not f:
        raise RuntimeError("В сборке нет файла .mrpack")
    tmp = DATA_DIR / "tmp" / f["filename"]
    _download(f["url"], tmp)
    try:
        return import_mrpack(str(tmp), title, callback)
    finally:
        tmp.unlink(missing_ok=True)


def duplicate_instance(inst: Instance, new_name: str) -> Instance:
    new = Instance(**{**asdict(inst), "name": unique_name(new_name)})
    shutil.copytree(inst.dir, new.dir)
    new.save()
    return new


# ---------- пресеты (один JSON-файл: версия, загрузчик, моды, память) ----------
def export_preset(inst: Instance, path: str) -> None:
    data = {"format": "openlauncher-preset-1", "name": inst.name, "mc_version": inst.mc_version,
            "loader": inst.loader, "ram_mb": inst.ram_mb, "jvm_args": inst.jvm_args,
            "mods": [{"project_id": m["project_id"], "title": m["title"], "kind": _entry_kind(m)}
                     for m in inst.mods]}
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


def import_preset(path: str, name: str | None = None) -> tuple[Instance, list[dict]]:
    d = json.loads(Path(path).read_text("utf-8"))
    if d.get("format") != "openlauncher-preset-1":
        raise ValueError("Это не файл пресета лаунчера")
    inst = Instance(unique_name(name or d["name"]), d["mc_version"], d["loader"],
                    ram_mb=d.get("ram_mb", 4096), jvm_args=d.get("jvm_args", ""))
    inst.save()
    return inst, d.get("mods", [])


# ---------- миры и бэкапы ----------
def backup_worlds(inst: Instance, keep: int = 10) -> Path | None:
    saves = inst.dir / "saves"
    if not saves.is_dir() or not any(saves.iterdir()):
        return None
    bdir = inst.dir / "backups"
    bdir.mkdir(exist_ok=True)
    stamp = time.strftime("saves-%Y%m%d-%H%M%S")
    dest, n = bdir / f"{stamp}.zip", 2
    while dest.exists():                      # не затираем бэкап, сделанный в ту же секунду
        dest, n = bdir / f"{stamp}-{n}.zip", n + 1
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for p in saves.rglob("*"):
            if p.is_file():
                try:
                    z.write(p, p.relative_to(saves).as_posix())
                except OSError:
                    pass  # файл занят запущенной игрой (session.lock)
    for old in sorted(bdir.glob("saves-*.zip"))[:-keep]:
        old.unlink(missing_ok=True)
    return dest


def list_worlds(inst: Instance) -> list[dict]:
    saves, out = inst.dir / "saves", []
    if saves.is_dir():
        for w in sorted(saves.iterdir()):
            if w.is_dir():
                size = sum(f.stat().st_size for f in w.rglob("*") if f.is_file())
                out.append({"name": w.name, "size": size, "mtime": w.stat().st_mtime})
    return out


def list_backups(inst: Instance) -> list[Path]:
    return sorted((inst.dir / "backups").glob("saves-*.zip"), reverse=True)


def restore_backup(inst: Instance, zip_path: str | Path) -> None:
    saves = inst.dir / "saves"
    root = saves.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():              # сначала проверяем архив, потом трогаем миры
            if not (saves / name).resolve().is_relative_to(root):
                raise ValueError("Небезопасный путь в архиве")
        backup_worlds(inst, keep=50)           # текущее состояние тоже сохраняем
        shutil.rmtree(saves, ignore_errors=True)
        saves.mkdir(parents=True)
        z.extractall(saves)


# ---------- иконка и экспорт сборки ----------
def set_icon(inst: Instance, src: str) -> None:
    name = "icon" + Path(src).suffix.lower()
    shutil.copy(src, inst.dir / name)
    inst.icon = name
    inst.save()


def _loader_version(inst: Instance) -> str | None:
    vid = inst.version_id
    try:
        if inst.loader in ("Fabric", "Quilt"):
            return vid.split("-")[2]
        if inst.loader == "NeoForge":
            return vid.split("-", 1)[1]
        if inst.loader == "Forge":
            return vid.split("-forge-")[1]
    except IndexError:
        pass
    return None


def export_mrpack(inst: Instance, path: str, version: str = "1.0.0") -> None:
    """Сборка в формате Modrinth (.mrpack): открывается в Modrinth App, Prism и этом лаунчере."""
    deps = {"minecraft": inst.mc_version}
    key = {"Fabric": "fabric-loader", "Quilt": "quilt-loader", "Forge": "forge",
           "NeoForge": "neoforge"}.get(inst.loader)
    lv = _loader_version(inst)
    if key and lv:
        deps[key] = lv

    files, listed = [], set()
    for m in inst.mods:
        k = _entry_kind(m)
        p = kind_dir(inst, k) / m["filename"]
        if p.exists() and m.get("sha1") and m.get("sha512") and m.get("url"):
            files.append({"path": f"{KINDS[k][0]}/{m['filename']}",
                          "hashes": {"sha1": m["sha1"], "sha512": m["sha512"]},
                          "env": {"client": "required", "server": "required"},
                          "downloads": [m["url"]], "fileSize": m.get("size") or p.stat().st_size})
            listed.add(p)
    index = {"formatVersion": 1, "game": "minecraft", "versionId": version, "name": inst.name,
             "summary": "", "files": files, "dependencies": deps}

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("modrinth.index.json", json.dumps(index, ensure_ascii=False, indent=2))
        for folder in ("config", "defaultconfigs", "kubejs", "scripts"):
            d = inst.dir / folder
            if d.is_dir():
                for f in d.rglob("*"):
                    if f.is_file():
                        z.write(f, f"overrides/{folder}/{f.relative_to(d).as_posix()}")
        for _, (folder, _) in KINDS.items():       # файлы, которых нет на Modrinth
            d = inst.dir / folder
            if d.is_dir():
                for f in d.iterdir():
                    if f.is_file() and f not in listed and f.suffix != ".disabled":
                        z.write(f, f"overrides/{folder}/{f.name}")


# ---------- диагностика вылетов ----------
_HINTS = [
    ("OutOfMemoryError", "Игре не хватило памяти. Увеличьте «Память» в настройках инстанса."),
    ("Could not reserve enough space", "Выделено больше памяти, чем есть на компьютере. Уменьшите «Память»."),
    ("UnsupportedClassVersionError", "Не та версия Java. Очистите поле «Java» в настройках: лаунчер подберёт нужную сам."),
    ("Missing or unsupported mandatory dependencies", "Моду не хватает другого мода или версия не подходит (какой именно, видно в логе)."),
    ("Incompatible mod set", "Набор модов несовместим. Отключите последние добавленные моды."),
    ("Mixin apply", "Конфликт модов. Отключайте по одному недавно добавленные, пока не запустится."),
    ("NoClassDefFoundError", "Не хватает мода-зависимости или мод сделан под другую версию игры."),
    ("GLFW error", "Проблема с графикой. Обновите драйвер видеокарты."),
    ("Failed to bind to port", "Порт занят: возможно, игра уже запущена."),
]


def diagnose(text: str) -> str:
    return "\n".join("• " + hint for key, hint in _HINTS if key in text)
