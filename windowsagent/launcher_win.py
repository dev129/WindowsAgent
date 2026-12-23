"""Friday 0.8 type bar, the Windows part: Start menu apps, Settings pages, a few commands, and files from
Windows' own search index (no indexer of our own, so nothing extra runs on the laptop)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from .launcher import Item

PALETTE = ["#1971c2", "#2f9e44", "#e8590c", "#5f3dc4", "#c2255c", "#0c8599", "#f08c00", "#364fc7"]

SETTINGS = [  # (name, ms-settings uri, extra words)
    ("Wi-Fi", "ms-settings:network-wifi", "wifi internet network"),
    ("Bluetooth", "ms-settings:bluetooth", "devices headphones"),
    ("Display", "ms-settings:display", "screen resolution brightness scale"),
    ("Change resolution", "ms-settings:display", "display screen"),
    ("Night light", "ms-settings:nightlight", "blue light"),
    ("Sound", "ms-settings:sound", "audio speaker volume"),
    ("Volume mixer", "ms-settings:apps-volume", "sound app volume"),
    ("Microphone privacy", "ms-settings:privacy-microphone", "mic"),
    ("Camera privacy", "ms-settings:privacy-webcam", "webcam"),
    ("Battery saver", "ms-settings:batterysaver", "power battery"),
    ("Power & sleep", "ms-settings:powersleep", "screen timeout"),
    ("Windows Update", "ms-settings:windowsupdate", "updates"),
    ("Apps & features", "ms-settings:appsfeatures", "uninstall programs"),
    ("Default apps", "ms-settings:defaultapps", "browser"),
    ("Startup apps", "ms-settings:startupapps", "autostart"),
    ("Storage", "ms-settings:storagesense", "disk space"),
    ("Notifications", "ms-settings:notifications", "alerts"),
    ("Focus assist", "ms-settings:quiethours", "do not disturb"),
    ("Mouse", "ms-settings:mousetouchpad", "pointer"),
    ("Touchpad", "ms-settings:devices-touchpad", "trackpad"),
    ("Keyboard", "ms-settings:keyboard", "typing"),
    ("Language", "ms-settings:regionlanguage", "hindi english input"),
    ("Date & time", "ms-settings:dateandtime", "clock timezone"),
    ("Colors", "ms-settings:colors", "dark mode light mode transparency"),
    ("Background", "ms-settings:personalization-background", "wallpaper"),
    ("Taskbar", "ms-settings:taskbar", "start"),
    ("Network status", "ms-settings:network-status", "internet"),
    ("VPN", "ms-settings:network-vpn", ""),
    ("Hotspot", "ms-settings:network-mobilehotspot", "mobile hotspot"),
    ("Printers", "ms-settings:printers", "scanner"),
    ("About this PC", "ms-settings:about", "system info ram"),
]

COMMANDS = [  # (name, action, subtitle); restart/shutdown go to Friday, which asks first
    ("Lock", "lock", "Lock the laptop"),
    ("Sleep", "ask:laptop sleep karo", "Friday asks first"),
    ("Restart", "ask:laptop restart karo", "Friday asks first"),
    ("Shut down", "ask:laptop shut down karo", "Friday asks first"),
    ("Recycle Bin", "open:shell:RecycleBinFolder", "Open"),
    ("Downloads", "open:shell:Downloads", "Folder"),
    ("Documents", "open:shell:Personal", "Folder"),
    ("Task Manager", "open:taskmgr.exe", "App"),
    ("Control Panel", "open:control.exe", "App"),
    ("Friday Settings", "rovy:settings", "Friday"),
    ("Friday Diagnose", "rovy:diagnose", "Friday check-up"),
]


def _color(name: str) -> str:
    return PALETTE[sum(map(ord, name)) % len(PALETTE)]


def start_menu_folders() -> list[Path]:
    out = []
    for env in ("ProgramData", "APPDATA"):
        base = os.environ.get(env)
        if base:
            p = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            if p.exists():
                out.append(p)
    return out


SKIP = re.compile(r"\b(uninstall|readme|help|license|documentation|website|manual|release notes|changelog)\b", re.I)


def shortcut_apps(folders: list[Path] | None = None) -> list[Item]:
    seen, out = set(), []
    for root in folders if folders is not None else start_menu_folders():
        for p in root.rglob("*"):
            if p.suffix.lower() not in (".lnk", ".url", ".appref-ms"):
                continue
            name = p.stem.strip()
            if not name or SKIP.search(name) or name.lower() in seen:
                continue
            seen.add(name.lower())
            out.append(Item("app:" + name.lower(), "app", name, "App", str(p), name[:1].upper(), _color(name)))
    return out


def store_apps(timeout: float = 20) -> list[Item]:  # pragma: no cover - Windows
    """Store / packaged apps (Calculator, Settings, WhatsApp...) from Get-StartApps, once."""
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
                           capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace",
                           creationflags=0x08000000)
        data = json.loads(r.stdout or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for d in data:
        name, aid = str(d.get("Name") or "").strip(), str(d.get("AppID") or "").strip()
        if not name or not aid or SKIP.search(name):
            continue
        if "!" not in aid and not aid.startswith("{") and "\\" in aid:
            continue  # plain .exe paths are already in the Start menu shortcuts
        out.append(Item("app:" + name.lower(), "app", name, "App", "shell:AppsFolder\\" + aid, name[:1].upper(), _color(name)))
    return out


def settings_items() -> list[Item]:
    out = [Item("set:" + n.lower(), "setting", n, "Windows setting", uri, "⚙", "#495057", alt=w)
           for n, uri, w in SETTINGS]
    out += [Item("cmd:" + n.lower(), "cmd", n, sub, act, n[:1], "#343a40") for n, act, sub in COMMANDS]
    return out


class Catalog:
    """Apps + settings + commands, built in the background at start and every 30 minutes."""

    def __init__(self):
        self.items: list[Item] = settings_items()
        self.built_at = 0.0
        self._lock = threading.Lock()
        self._building = False

    def refresh(self, force: bool = False) -> None:
        if self._building or (not force and time.monotonic() - self.built_at < 1800 and self.built_at):
            return
        self._building = True

        def work():
            try:
                apps = shortcut_apps()
                names = {a.title.lower() for a in apps}
                if sys.platform == "win32":
                    apps += [a for a in store_apps() if a.title.lower() not in names]
                with self._lock:
                    self.items = apps + settings_items()
                    self.built_at = time.monotonic()
            finally:
                self._building = False
        threading.Thread(target=work, name="launcher-catalog", daemon=True).start()

    def all(self) -> list[Item]:
        with self._lock:
            return list(self.items)


def _sql_text(q: str) -> str:
    q = re.sub(r"[%_\[\]]", " ", q).replace("'", "''")
    return re.sub(r"\s+", " ", q).strip()


def search_files(query: str, limit: int = 6) -> list[Item]:  # pragma: no cover - Windows
    """Names of files and folders in the user's folders, from the Windows Search index (newest first)."""
    q = _sql_text(query)
    if len(q) < 3:
        return []
    try:
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
    except Exception:  # noqa: BLE001
        return []
    home = str(Path.home()).replace("\\", "/")
    like = " AND ".join(f"System.ItemNameDisplay LIKE '%{w}%'" for w in q.split()[:4])
    sql = (f"SELECT TOP {int(limit)} System.ItemPathDisplay, System.ItemNameDisplay, System.ItemType, System.DateModified "
           f"FROM SystemIndex WHERE SCOPE='file:{home}' AND {like} ORDER BY System.DateModified DESC")
    out = []
    try:
        conn = comtypes.client.CreateObject("ADODB.Connection")
        conn.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
        rs = comtypes.client.CreateObject("ADODB.Recordset")
        rs.Open(sql, conn)
        while not rs.EOF:
            path = str(rs.Fields.Item("System.ItemPathDisplay").Value or "")
            name = str(rs.Fields.Item("System.ItemNameDisplay").Value or "")
            typ = str(rs.Fields.Item("System.ItemType").Value or "")
            if path and name:
                folder = typ.lower() in ("directory", "folder", "") and Path(path).is_dir()
                parent = str(Path(path).parent).replace(str(Path.home()), "~")
                ext = Path(name).suffix.lstrip(".").upper()[:4]
                out.append(Item("file:" + path.lower(), "folder" if folder else "file", name,
                                ("Folder · " if folder else "File · ") + parent, path,
                                "📁" if folder else (ext or "📄"), "#f08c00" if folder else "#e8590c"))
            rs.MoveNext()
        rs.Close()
        conn.Close()
    except Exception:  # noqa: BLE001 - Windows Search off / not on this PC: no file rows
        return []
    return out


def open_target(item: Item) -> bool:  # pragma: no cover - Windows
    t = item.target
    try:
        if item.kind == "app" and t.startswith("shell:AppsFolder\\"):
            subprocess.Popen(["explorer.exe", t], creationflags=0x08000000)
        elif item.kind == "cmd" and t.startswith("open:"):
            target = t[5:]
            if target.startswith("shell:"):
                subprocess.Popen(["explorer.exe", target], creationflags=0x08000000)
            else:
                os.startfile(target)
        else:
            os.startfile(t)
        return True
    except OSError:
        return False


def open_folder(item: Item) -> bool:  # pragma: no cover - Windows
    if item.kind not in ("file", "folder", "app") or not item.target or item.target.startswith("shell:"):
        return False
    try:
        subprocess.Popen(["explorer.exe", "/select,", item.target], creationflags=0x08000000)
        return True
    except OSError:
        return False
