"""Логика лаунчера: инстансы, установка игры и загрузчиков, моды Modrinth, запуск."""
import hashlib
import os
import socket
import struct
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
__version__ = "0.3.1"
UA = f"{APP_NAME}/{__version__} (personal project)"

DATA_DIR = Path.home() / ".openlauncher"
MC_DIR = DATA_DIR / "minecraft"          # общие версии, библиотеки, ассеты
INST_DIR = DATA_DIR / "instances"        # у каждого инстанса свои моды и настройки
CONFIG = DATA_DIR / "config.json"
ERROR_LOG = DATA_DIR / "launcher-errors.log"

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
    if isinstance(e, BadResponse):
        return str(e) + " Попробуйте ещё раз чуть позже."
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
    "update_check": True, "update_dismissed_until": 0, "achievements": [],
    "servers": [], "events": [], "first_launch": 0, "sort_instances": "recent",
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
    pinned: bool = False
    launches: int = 0
    created: float = 0.0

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
            data = json.loads(p.read_text("utf-8"))
            out.append(Instance(**{k: v for k, v in data.items() if k in Instance.__dataclass_fields__}))
        except Exception:
            pass
    return sorted(out, key=lambda i: (not i.pinned, -i.last_played, i.name.lower()))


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


def _mc_at_least(version: str, want: tuple) -> bool:
    nums = []
    for part in re.split(r"[^0-9]+", version):
        if part:
            nums.append(int(part))
    return tuple(nums[:len(want)]) >= want


# ---------- установка игры ----------
def bundled_java(mc_version: str) -> str | None:
    """Java, которую Mojang runtime уже скачал вместе с игрой; системная Java не нужна."""
    try:
        info = mll.runtime.get_version_runtime_information(mc_version, str(MC_DIR))
        if info:
            return mll.runtime.get_executable_path(info["name"], str(MC_DIR))
    except Exception:
        pass
    for name in mll.runtime.get_installed_jvm_runtimes(str(MC_DIR)):
        path = mll.runtime.get_executable_path(name, str(MC_DIR))
        if path:
            return path
    return None


def install_instance(inst: Instance, callback: dict | None = None) -> None:
    mll.install.install_minecraft_version(inst.mc_version, str(MC_DIR), callback=callback)
    if inst.loader == "Vanilla":
        inst.version_id = inst.mc_version
    else:
        loader = mll.mod_loader.get_mod_loader(_LOADER_IDS[inst.loader])
        java = inst.java_path or bundled_java(inst.mc_version)
        inst.version_id = loader.install(inst.mc_version, str(MC_DIR), callback=callback, java=java)
    inst.save()


def launch(inst: Instance, nick: str) -> subprocess.Popen:
    opts = {
        "username": nick,
        "uuid": offline_uuid(nick),
        "token": "0",
        "gameDirectory": str(inst.dir),
        "launcherName": APP_NAME,
        "launcherVersion": __version__,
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
        if _mc_at_least(inst.mc_version, (1, 20)):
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


class BadResponse(Exception):
    """Сервер вернул не то, что мы ждали (пустой или битый ответ)."""


def _s(v, default="") -> str:
    return v if isinstance(v, str) else default


def sanitize_hits(raw) -> list[dict]:
    """Результаты поиска приводятся к безопасному виду: чужие данные не должны ронять интерфейс."""
    if not isinstance(raw, list):
        raise BadResponse("Каталог вернул неожиданный ответ.")
    out = []
    for h in raw:
        if not isinstance(h, dict):
            continue
        pid, title = _s(h.get("project_id")), _s(h.get("title")).strip()
        if not pid or not title:
            continue
        dl = h.get("downloads")
        out.append({**h, "project_id": pid, "title": title, "slug": _s(h.get("slug")),
                    "author": _s(h.get("author")), "description": _s(h.get("description")),
                    "downloads": dl if isinstance(dl, int) and dl >= 0 else 0,
                    "icon_url": _s(h.get("icon_url")) or None})
    return out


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
    try:
        data = r.json()
    except ValueError as e:
        raise BadResponse("Каталог вернул нечитаемый ответ.") from e
    return sanitize_hits(data.get("hits") if isinstance(data, dict) else None)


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
    try:
        data = r.json()
    except ValueError as e:
        raise BadResponse("Сервер вернул нечитаемый список версий.") from e
    if not isinstance(data, list):
        raise BadResponse("Сервер вернул неожиданный список версий.")
    # версия без файлов нам бесполезна
    return [v for v in data if isinstance(v, dict) and v.get("id") and isinstance(v.get("files"), list) and v["files"]]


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
        if not isinstance(ver, dict) or not ver.get("files"):
            raise BadResponse("У этой версии нет файлов для скачивания.")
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


def plan_updates(inst: Instance) -> list[dict]:
    """Что можно обновить под ТЕКУЩУЮ версию игры и загрузчик: [{'entry','ver','old','new'}]. Ничего не меняет."""
    from concurrent.futures import ThreadPoolExecutor

    def one(m):
        try:
            ver = _best_version(m["project_id"], inst, _entry_kind(m))
        except (requests.RequestException, BadResponse):
            return None
        if ver and ver["id"] != m.get("version_id"):
            return {"entry": m, "ver": ver, "old": m.get("version", ""), "new": ver.get("version_number", "?")}
        return None

    with ThreadPoolExecutor(6) as ex:
        return [x for x in ex.map(one, list(inst.mods)) if x]


def check_updates(inst: Instance) -> list[dict]:
    return [p["entry"] for p in plan_updates(inst)]


def apply_updates(inst: Instance, items: list[dict], status=None, cancelled=None) -> dict:
    """Обновляет выбранное вместе с зависимостями. Перед этим бэкап миров. Старый файл удаляется только
    после успешной загрузки нового (это делает install_mod), поэтому сбой не оставляет мод без файла."""
    status = status or (lambda s: None)
    cancelled = cancelled or (lambda: False)
    try:
        backup_worlds(inst)
    except Exception:
        pass
    report = {"updated": [], "failed": []}
    for it in items:
        if cancelled():
            raise Cancelled()
        m = it["entry"]
        status(f"Обновляю: {m['title']}")
        try:
            install_mod(inst, m["project_id"], m["title"], _entry_kind(m), with_deps=True, version_id=it["ver"]["id"])
            report["updated"].append((m["title"], it.get("old", ""), it.get("new", "")))
        except Cancelled:
            raise
        except Exception as e:
            report["failed"].append((m["title"], friendly_error(e)))
    return report


def plan_version_change(inst: Instance, mc: str, loader: str) -> dict:
    """Что станет с установленным при смене версии/загрузчика. Ничего не меняет, только спрашивает каталог."""
    from concurrent.futures import ThreadPoolExecutor
    tmp = Instance(**{**asdict(inst), "mc_version": mc, "loader": loader})

    def one(m):
        return m, _best_version(m["project_id"], tmp, _entry_kind(m))   # сетевые ошибки прерывают план

    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(one, list(inst.mods)))
    return {"mc": mc, "loader": loader, "from": (inst.mc_version, inst.loader),
            "ok": [(m, v) for m, v in res if v], "missing": [m for m, v in res if not v],
            "untracked": [e["filename"] for e in list_installed(inst) if not e["tracked"] and e["kind"] == "mod"]}


def apply_version_change(inst: Instance, plan: dict, actions: dict | None = None, callback=None, status=None,
                         cancelled=None, backup: bool = True) -> dict:
    """Меняет версию игры и загрузчик, переносит моды. actions: {project_id: 'disable'|'delete'} для тех, что не
    переносятся (по умолчанию выключаются), '__untracked__': 'disable' выключает ещё и ручные файлы.
    Порядок безопасный: бэкап, затем игра (при сбое инстанс не тронут), затем моды."""
    status = status or (lambda s: None)
    cancelled = cancelled or (lambda: False)
    actions = actions or {}
    if backup:
        status("Делаю бэкап миров…")
        backup_worlds(inst, keep=20)
    if cancelled():
        raise Cancelled()
    new = Instance(**{**asdict(inst), "mc_version": plan["mc"], "loader": plan["loader"], "version_id": ""})
    status("Устанавливаю игру…")
    install_instance(new, callback)                      # при ошибке или отмене inst остаётся прежним
    report = {"updated": [], "disabled": [], "deleted": [], "failed": [], "untracked": list(plan["untracked"])}
    moved = set()
    for m, ver in plan["ok"]:
        status(f"Переношу: {m['title']}")
        try:
            install_mod(new, m["project_id"], m["title"], _entry_kind(m), with_deps=True, version_id=ver["id"])
            moved.add(m["project_id"])
            report["updated"].append((m["title"], m.get("version", ""), ver.get("version_number", "?")))
        except Exception as e:
            report["failed"].append((m["title"], friendly_error(e)))
    for m in [x for x in list(new.mods) if x["project_id"] not in moved]:   # не перенеслись: ни один старый мод не остаётся включённым
        kind, fn = _entry_kind(m), m["filename"]
        if actions.get(m["project_id"]) == "delete":
            remove_entry(new, kind, fn)
            report["deleted"].append(m["title"])
        else:
            p = kind_dir(new, kind) / fn
            if p.exists():
                toggle_entry(new, kind, fn)
            report["disabled"].append(m["title"])
    if actions.get("__untracked__") == "disable":
        for e in list_installed(new):
            if not e["tracked"] and e["kind"] == "mod" and e["enabled"]:
                toggle_entry(new, "mod", e["filename"])
    new.save()
    for f in ("mc_version", "loader", "version_id", "mods"):
        setattr(inst, f, getattr(new, f))
    return report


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
# Известные несовместимые пары: в пресеты их вместе класть нельзя (проверяет smoke_test).
CONFLICTS = [
    {"sodium", "optifine"}, {"sodium", "embeddium"}, {"sodium", "rubidium"}, {"embeddium", "rubidium"},
    {"iris", "oculus"}, {"lithium", "canary"}, {"lithium", "radium"},
    {"jei", "emi"}, {"jei", "roughly-enough-items"}, {"emi", "roughly-enough-items"},
    {"xaeros-minimap", "journeymap"}, {"xaeros-minimap", "voxelmap"}, {"journeymap", "voxelmap"},
    {"starlight", "phosphor"},
]


def find_conflicts(slugs) -> list[tuple[str, str]]:
    have = set(slugs)
    return [tuple(sorted(pair)) for pair in CONFLICTS if pair <= have]


def load_presets() -> list[dict]:
    out = []
    for p in sorted(resource_path("presets").glob("*.json")):
        try:
            out.append(json.loads(p.read_text("utf-8")))
        except Exception:
            pass
    return sorted(out, key=lambda x: x.get("order", 99))


def preset_loaders(p: dict) -> list[str]:
    return list(p.get("loaders") or [p.get("loader", "Vanilla")])


def preset_entries(p: dict, loader: str) -> list[dict]:
    """Всё, что ставит пресет под выбранный загрузчик: [{'slug','alt':[...],'kind'}]."""
    raw = [("mod", m) for m in p.get("mods", [])]
    raw += [("mod", m) for m in (p.get("mods_by_loader") or {}).get(loader, [])]
    raw += [("shader", m) for m in p.get("shaders", [])]
    raw += [("resourcepack", m) for m in p.get("resourcepacks", [])]
    seen, out = set(), []
    for kind, m in raw:
        d = {"slug": m, "alt": []} if isinstance(m, str) else {"slug": m["slug"], "alt": list(m.get("alt", []))}
        if d["slug"] in seen:
            continue
        seen.add(d["slug"])
        out.append({**d, "kind": kind})
    return out


def preset_mod_count(p: dict, loader: str | None = None) -> int:
    loader = loader or preset_loaders(p)[0]
    return sum(1 for e in preset_entries(p, loader) if e["kind"] == "mod")


def project_coverage(slugs) -> dict:
    """Одним-двумя запросами узнаёт, существуют ли проекты и под какие версии/загрузчики они есть.
    Возвращает {slug_или_id: {'game_versions': set, 'loaders': set}}; нет ключа = проекта не существует."""
    cov: dict = {}
    slugs = list(dict.fromkeys(slugs))
    for i in range(0, len(slugs), 40):
        chunk = slugs[i:i + 40]
        r = _http.get(f"{API}/projects", params={"ids": json.dumps(chunk)}, timeout=20)
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list):
            raise BadResponse("Сервер вернул неожиданный ответ при проверке модов.")
        for pr in data:
            if not isinstance(pr, dict):
                continue
            info = {"game_versions": set(pr.get("game_versions") or []), "loaders": set(pr.get("loaders") or []),
                    "title": pr.get("title", "")}
            for key in (pr.get("slug"), pr.get("id")):
                if key:
                    cov[key] = info
    return cov


def _supports(info: dict | None, kind: str, mc: str, loader: str) -> bool:
    if not info or mc not in info["game_versions"]:
        return False
    if kind == "mod" and loader != "Vanilla":
        want = {loader.lower()} | ({"fabric"} if loader == "Quilt" else set())
        return bool(want & info["loaders"])
    return True


def check_preset(p: dict, mc: str, loader: str, coverage: dict) -> dict:
    """{'found': [(entry, подходящий_slug)], 'missing': [entry]} для пары версия+загрузчик."""
    found, missing = [], []
    for e in preset_entries(p, loader):
        for slug in [e["slug"], *e["alt"]]:
            if _supports(coverage.get(slug), e["kind"], mc, loader):
                found.append((e, slug))
                break
        else:
            missing.append(e)
    return {"found": found, "missing": missing}


def preset_coverage(p: dict, loader: str) -> dict:
    slugs = [s for e in preset_entries(p, loader) for s in (e["slug"], *e["alt"])]
    return project_coverage(slugs) if slugs else {}


def resolve_preset_version(p: dict, loader: str | None = None, coverage: dict | None = None) -> str:
    """Новейшая версия, под которую собирается ВЕСЬ пресет; если такой нет, версия с наибольшим покрытием."""
    want = p.get("mc_version", "latest")
    if want != "latest":
        return want
    loader = loader or preset_loaders(p)[0]
    releases = minecraft_versions(False)[:48]                # новые первыми; большие сборки живут на старых версиях
    cands = []
    for v in releases:
        try:
            if loader_supports(loader, v):
                cands.append(v)
        except Exception:
            break
    if not cands:
        return releases[0]
    if not preset_entries(p, loader):
        return cands[0]
    cov = coverage if coverage is not None else preset_coverage(p, loader)
    best, best_n = cands[0], -1
    for v in cands:
        n = len(check_preset(p, v, loader, cov)["found"])
        if n > best_n:
            best, best_n = v, n
        if not check_preset(p, v, loader, cov)["missing"]:
            return v
    return best


def write_options(inst: Instance, opts: dict) -> None:
    p = inst.dir / "options.txt"
    if not p.exists():                            # настройки игрока не затираем
        p.write_text("".join(f"{k}:{v}\n" for k, v in opts.items()), "utf-8")


def create_from_preset(preset: dict, callback: dict | None = None, status=None, cancelled=None, *,
                       mc: str | None = None, loader: str | None = None, name: str | None = None,
                       ram: int | None = None, precheck: dict | None = None) -> tuple["Instance", list[str]]:
    """Создаёт инстанс по пресету. Ставит только то, что реально есть под версию и загрузчик.
    Возвращает (инстанс, не_поставилось): названия модов, которых нет под эту версию, и те, что не скачались."""
    status = status or (lambda s: None)
    cancelled = cancelled or (lambda: False)
    loader = loader or preset_loaders(preset)[0]
    status("Проверяю моды в каталоге…")
    entries = preset_entries(preset, loader)
    if precheck is None and entries:
        cov = preset_coverage(preset, loader)
        mc = mc or resolve_preset_version(preset, loader, cov)
        precheck = check_preset(preset, mc, loader, cov)
    mc = mc or resolve_preset_version(preset, loader)
    precheck = precheck or {"found": [], "missing": []}
    ram = min(ram or preset.get("ram_mb") or recommended_ram(loader, len(entries)), max_game_ram_mb())
    inst = Instance(unique_name(name or preset["name"]), mc, loader, ram_mb=ram,
                    jvm_args=preset.get("jvm_args", ""))
    inst.save()
    failed: list[str] = [e["slug"] for e in precheck["missing"]]
    try:
        install_instance(inst, callback)
        if preset.get("options"):
            write_options(inst, preset["options"])
        for e, slug in precheck["found"]:
            if cancelled():
                raise Cancelled()
            status(f"Ставлю: {slug}")
            try:
                install_mod(inst, slug, kind=e["kind"])
            except Cancelled:
                raise
            except Exception:
                failed.append(e["slug"])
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
    mll.mrpack.install_mrpack(path, str(MC_DIR), modpack_directory=str(inst.dir), callback=callback)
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


# ---------- импорт из других лаунчеров ----------
_IMPORT_DIRS = ("mods", "config", "saves", "resourcepacks", "shaderpacks", "kubejs", "scripts")
_IMPORT_FILES = ("options.txt", "optionsof.txt", "servers.dat", "usercache.json")


def _dir_size(path: Path) -> int:
    total = 0
    for f in path.rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total


def _loader_from_text(text: str) -> str:
    t = text.lower()
    for key, name in (("neoforge", "NeoForge"), ("quilt", "Quilt"), ("fabric", "Fabric"), ("forge", "Forge")):
        if key in t:
            return name
    return "Vanilla"


def describe_import_folder(path: str | Path) -> dict | None:
    """Опознаёт папку сборки CurseForge / Prism / MultiMC / Modrinth App / .minecraft / TLauncher."""
    path = Path(path)
    if not path.is_dir():
        return None
    game = path / ".minecraft" if (path / ".minecraft").is_dir() else path
    name, mc, loader, source = path.name, "", "Vanilla", "папка"
    mmc = path / "mmc-pack.json"
    cf = path / "minecraftinstance.json"
    if mmc.exists():
        source = "Prism / MultiMC"
        try:
            comps = json.loads(mmc.read_text("utf-8")).get("components", [])
            for c in comps:
                uid = str(c.get("uid", ""))
                if uid == "net.minecraft":
                    mc = str(c.get("version", ""))
                loader = _loader_from_text(uid) if _loader_from_text(uid) != "Vanilla" else loader
        except Exception:
            pass
        cfg = path / "instance.cfg"
        if cfg.exists():
            for line in cfg.read_text("utf-8", "replace").splitlines():
                if line.startswith("name="):
                    name = line[5:].strip() or name
    elif cf.exists():
        source = "CurseForge"
        try:
            data = json.loads(cf.read_text("utf-8"))
            name = data.get("name") or name
            mc = str(data.get("gameVersion") or "")
            loader = _loader_from_text(str(data.get("baseModLoader", {}).get("name", "")))
        except Exception:
            pass
    elif (game / "mods").is_dir() or (game / "saves").is_dir() or (game / "versions").is_dir():
        source = "Modrinth App" if "modrinth" in str(path).lower() else ".minecraft / TLauncher"
        versions = game / "versions"
        if versions.is_dir():
            cands = sorted((d.name for d in versions.iterdir() if d.is_dir()), reverse=True)
            for cand in cands:
                m = re.search(r"\d+\.\d+(?:\.\d+)?", cand)
                if m:
                    mc, loader = m.group(0), _loader_from_text(cand)
                    break
    else:
        return None
    mods = len(list((game / "mods").glob("*.jar*"))) if (game / "mods").is_dir() else 0
    return {"path": str(path), "game_dir": str(game), "name": name, "mc_version": mc or "1.21.1",
            "loader": loader, "mods": mods, "size": _dir_size(game), "source": source}


def find_import_candidates(roots: list[str | Path] | None = None) -> list[dict]:
    home = Path.home()
    if roots is None:
        roots = [home / "curseforge" / "minecraft" / "Instances",
                 home / "AppData" / "Roaming" / "PrismLauncher" / "instances",
                 home / "AppData" / "Roaming" / "ModrinthApp" / "profiles",
                 home / "AppData" / "Roaming" / ".minecraft",
                 home / ".local" / "share" / "PrismLauncher" / "instances",
                 home / ".minecraft"]
    out, seen = [], set()
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        cands = [root] if describe_import_folder(root) and root.name == ".minecraft" else \
            [d for d in sorted(root.iterdir()) if d.is_dir()]
        for cand in cands:
            info = describe_import_folder(cand)
            if info and info["path"] not in seen:
                seen.add(info["path"])
                out.append(info)
    return out


def import_instance_folder(info: dict, status=None, cancelled=None) -> Instance:
    """Копирует сборку в новый инстанс; исходная папка не трогается."""
    status = status or (lambda s: None)
    cancelled = cancelled or (lambda: False)
    game = Path(info["game_dir"])
    inst = Instance(unique_name(info["name"]), info["mc_version"], info["loader"],
                    ram_mb=recommended_ram(info["loader"], info.get("mods", 0)), created=time.time())
    inst.save()
    try:
        for name in _IMPORT_DIRS:
            src = game / name
            if src.is_dir():
                if cancelled():
                    raise Cancelled()
                status(f"Копирую {name}…")
                shutil.copytree(src, inst.dir / name, dirs_exist_ok=True)
        for name in _IMPORT_FILES:
            src = game / name
            if src.is_file():
                shutil.copy2(src, inst.dir / name)
    except BaseException:
        delete_instance(inst)
        raise
    inst.save()
    return inst


# ---------- автообновление лаунчера (GitHub Releases) ----------
RELEASES_API = "https://api.github.com/repos/gugrisha2013-maker/openlauncher/releases/latest"


def _version_tuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


def parse_release(data: dict) -> dict | None:
    tag = str(data.get("tag_name") or "")
    if _version_tuple(tag) <= _version_tuple(__version__):
        return None
    assets = data.get("assets", [])
    # Портативный zip важнее exe: он ставится сам, без браузера и ручной замены.
    asset = next((a for a in assets
                  if "portable" in str(a.get("name", "")).lower()
                  and str(a.get("name", "")).lower().endswith(".zip")), None)
    if asset is None:
        asset = next((a for a in assets
                      if str(a.get("name", "")).lower().endswith(".exe")), None)
    return {"version": tag.lstrip("v"), "url": data.get("html_url", ""),
            "notes": str(data.get("body") or "").strip()[:600],
            "asset_url": (asset or {}).get("browser_download_url", ""),
            "asset_name": (asset or {}).get("name", ""), "size": (asset or {}).get("size", 0)}


def portable_install_dir() -> Path | None:
    """Папка портативной сборки (рядом OpenLauncher.exe и app/), иначе None."""
    exe_dir = Path(sys.executable).resolve().parent
    if (exe_dir / "app" / "core.py").is_file() and (exe_dir / "Lib" / "site-packages").is_dir():
        return exe_dir
    return None


def apply_portable_update(zip_path: str | Path, install_dir: str | Path) -> int:
    """Ставит обновление из портативного zip поверх текущей папки, с бэкапом app/.

    Runtime (подписанный exe и DLL) не трогаем: он одинаковый и занят процессом.
    Обновляются только app/ и README.txt. Возвращает число заменённых файлов.
    """
    install = Path(install_dir)
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        # Корень внутри zip может быть OpenLauncher/ или сразу app/.
        prefix = "OpenLauncher/" if any(n.startswith("OpenLauncher/app/") for n in names) else ""
        wanted = [n for n in names
                  if n.startswith(prefix + "app/") and not n.endswith("/")
                  or n == prefix + "README.txt"]
        if not any(n == prefix + "app/core.py" for n in wanted):
            raise BadResponse("В архиве обновления нет папки app, файл не тот.")
        for n in wanted:  # защита от zip-slip
            rel = n[len(prefix):]
            if rel.startswith("/") or ".." in Path(rel).parts:
                raise BadResponse("Архив обновления повреждён (плохой путь внутри).")
        backup = install / "app-backup"
        if (install / "app").is_dir():
            shutil.rmtree(backup, ignore_errors=True)
            shutil.copytree(install / "app", backup)
        try:
            count = 0
            for n in wanted:
                dest = install / n[len(prefix):]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(n))
                count += 1
        except BaseException:
            if backup.is_dir():  # откат, чтобы лаунчер не остался наполовину новым
                shutil.rmtree(install / "app", ignore_errors=True)
                shutil.copytree(backup, install / "app")
            raise
    return count


def check_launcher_update() -> dict | None:
    """Тихо возвращает None без интернета или если обновлений нет."""
    try:
        r = _http.get(RELEASES_API, timeout=8)
        r.raise_for_status()
        return parse_release(r.json())
    except Exception:
        return None


def download_launcher_update(info: dict, dest_dir: str | Path | None = None) -> Path:
    dest = Path(dest_dir or DATA_DIR) / (info["asset_name"] or "OpenLauncher-update.exe")
    _download(info["asset_url"], dest)
    if info.get("size") and dest.stat().st_size != info["size"]:
        dest.unlink(missing_ok=True)
        raise BadResponse("Скачанный файл обновления повреждён (размер не совпал).")
    return dest


# ---------- серверы: Server List Ping ----------
def _varint(n: int) -> bytes:
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def _read_varint(sock: socket.socket) -> int:
    value = shift = 0
    while True:
        chunk = sock.recv(1)
        if not chunk:
            raise ConnectionError("сервер закрыл соединение")
        value |= (chunk[0] & 0x7F) << shift
        if not chunk[0] & 0x80:
            return value
        shift += 7


def parse_server_status(data: dict, latency_ms: int) -> dict:
    desc = data.get("description", "")
    if isinstance(desc, dict):
        desc = desc.get("text", "") + "".join(
            str(x.get("text", "")) for x in desc.get("extra", []) if isinstance(x, dict))
    desc = re.sub(r"§.", "", str(desc))
    players = data.get("players") or {}
    return {"online": True, "motd": desc.strip(), "players": players.get("online", 0),
            "max": players.get("max", 0), "version": (data.get("version") or {}).get("name", ""),
            "latency_ms": latency_ms}


def ping_server(address: str, timeout: float = 4.0) -> dict:
    host, _, port_s = address.partition(":")
    port = int(port_s or 25565)
    started = time.time()
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        handshake = b"\x00" + _varint(767) + _varint(len(host.encode())) + host.encode() \
            + struct.pack(">H", port) + _varint(1)
        sock.sendall(_varint(len(handshake)) + handshake + b"\x01\x00")
        _read_varint(sock)          # длина пакета
        _read_varint(sock)          # id пакета
        length = _read_varint(sock)
        raw = b""
        while len(raw) < length:
            chunk = sock.recv(min(65536, length - len(raw)))
            if not chunk:
                break
            raw += chunk
    return parse_server_status(json.loads(raw.decode("utf-8", "replace")),
                               int((time.time() - started) * 1000))


# ---------- профиль, достижения, лента событий ----------
ACHIEVEMENTS = [
    ("first_launch", "Первый запуск", "Запустить игру первый раз"),
    ("ten_hours", "10 часов в игре", "Наиграть суммарно 10 часов"),
    ("big_pack", "Большая сборка", "Сборка из 30 и более модов"),
    ("imported", "Переезд", "Импортировать сборку из другого лаунчера"),
    ("five_instances", "Коллекционер", "Иметь 5 инстансов"),
    ("preset", "Готовое решение", "Создать инстанс из пресета"),
]


def profile_stats(instances: list[Instance] | None = None) -> dict:
    instances = instances if instances is not None else list_instances()
    total = sum(i.play_seconds for i in instances)
    favourite = max(instances, key=lambda i: i.play_seconds, default=None)
    return {"instances": len(instances), "play_seconds": total,
            "launches": sum(i.launches for i in instances),
            "favourite": favourite.name if favourite and favourite.play_seconds else "",
            "mods": sum(len(list_installed(i)) for i in instances)}


def earned_achievements(cfg: dict, instances: list[Instance] | None = None) -> list[str]:
    instances = instances if instances is not None else list_instances()
    stats = profile_stats(instances)
    earned = set(cfg.get("achievements") or [])
    if stats["launches"] >= 1:
        earned.add("first_launch")
    if stats["play_seconds"] >= 10 * 3600:
        earned.add("ten_hours")
    if any(len(list_installed(i)) >= 30 for i in instances):
        earned.add("big_pack")
    if len(instances) >= 5:
        earned.add("five_instances")
    return sorted(earned)


def log_event(cfg: dict, text: str) -> None:
    events = list(cfg.get("events") or [])
    events.append({"time": time.time(), "text": text})
    cfg["events"] = events[-50:]


def all_screenshots(instances: list[Instance] | None = None, limit: int = 60) -> list[Path]:
    instances = instances if instances is not None else list_instances()
    shots = [p for i in instances for p in list_screenshots(i, limit)]
    return sorted(shots, key=lambda p: p.stat().st_mtime, reverse=True)[:limit]


TIPS = [
    "Совет: пресеты «Техно» и «Магия» собираются лучше на версиях, где есть все моды, лаунчер подберёт её сам.",
    "Совет: перед сменой версии сборки лаунчер предлагает бэкап миров, не отказывайтесь.",
    "Совет: закрепите любимую сборку, она будет первой на главной.",
    "Совет: импорт из CurseForge и Prism копирует миры и конфиги, исходная сборка не трогается.",
    "Совет: серверы с пингом живут в профиле, оттуда можно зайти в один клик.",
]
