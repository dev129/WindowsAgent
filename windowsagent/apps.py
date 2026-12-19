"""Finding and launching installed programs (Start menu apps, Store apps) and opening URLs."""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass

CREATE_NO_WINDOW = 0x08000000

# Common names people use that differ from the Start menu name.
ALIASES = {
    "chrome": "google chrome", "edge": "microsoft edge", "browser": "microsoft edge",
    "word": "word", "excel": "excel", "powerpoint": "powerpoint", "ppt": "powerpoint",
    "vscode": "visual studio code", "vs code": "visual studio code", "code": "visual studio code",
    "cmd": "command prompt", "terminal": "terminal", "notepad": "notepad", "calc": "calculator",
    "settings": "settings", "explorer": "file explorer", "files": "file explorer",
    "whatsapp": "whatsapp", "spotify": "spotify", "teams": "microsoft teams",
    "file manager": "file explorer", "paint": "paint", "photos": "photos",
}
# Fallbacks that always exist even if Get-StartApps fails.
BUILTIN = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "file explorer": "explorer.exe",
    "command prompt": "cmd.exe", "paint": "mspaint.exe", "task manager": "taskmgr.exe",
    "settings": "ms-settings:", "microsoft edge": "microsoft-edge:",
}


@dataclass
class App:
    name: str
    app_id: str  # AppUserModelID / path for shell:AppsFolder, or a command for BUILTIN


class AppIndex:
    def __init__(self) -> None:
        self._apps: list[App] = []
        self._loaded = 0.0
        self._lock = threading.Lock()

    def refresh(self, force: bool = False) -> list[App]:
        with self._lock:
            if self._apps and not force and time.time() - self._loaded < 600:
                return self._apps
            apps: list[App] = []
            try:
                out = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                     "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
                    capture_output=True, timeout=25, creationflags=CREATE_NO_WINDOW)
                data = json.loads(out.stdout.decode("utf-8", "replace") or "[]")
                if isinstance(data, dict):
                    data = [data]
                for d in data:
                    if d.get("Name") and d.get("AppID"):
                        apps.append(App(d["Name"], d["AppID"]))
            except Exception:
                pass
            self._apps = apps
            self._loaded = time.time()
            return apps

    def find(self, query: str) -> App | None:
        q = re.sub(r"\s+", " ", query.lower().strip())
        if not q:
            return None
        q = ALIASES.get(q, q)
        apps = self.refresh()
        by_name = {a.name.lower(): a for a in apps}
        if q in by_name:
            return by_name[q]
        # starts-with, then contains (prefer shorter names: "Excel" over "Excel Viewer")
        for test in (lambda n: n.startswith(q), lambda n: q in n,
                     lambda n: all(w in n for w in q.split())):
            hits = sorted((a for a in apps if test(a.name.lower())), key=lambda a: len(a.name))
            hits = [a for a in hits if not re.search(r"uninstall|readme|help|documentation", a.name, re.I)]
            if hits:
                return hits[0]
        close = difflib.get_close_matches(q, list(by_name), n=1, cutoff=0.75)
        if close:
            return by_name[close[0]]
        if q in BUILTIN:
            return App(q.title(), "builtin:" + BUILTIN[q])
        return None

    @staticmethod
    def launch(app: App) -> bool:
        try:
            if app.app_id.startswith("builtin:"):
                target = app.app_id[len("builtin:"):]
                os.startfile(target)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app.app_id}"],
                                 creationflags=CREATE_NO_WINDOW)
            return True
        except Exception:
            return False


def open_url(url: str) -> bool:
    if not re.match(r"^https?://", url, re.I):
        return False
    try:
        os.startfile(url)  # default browser  # type: ignore[attr-defined]
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- new browser windows (0.4.0)

def exe_from_command(cmd: str) -> str:
    """'"C:\\...\\chrome.exe" --single-argument %1' -> the exe path."""
    cmd = (cmd or "").strip()
    if cmd.startswith('"'):
        return cmd[1:].split('"', 1)[0]
    m = re.match(r"(.+?\.exe)\b", cmd, re.I)
    return m.group(1) if m else ""


def new_window_args(exe: str, url: str) -> list[str]:
    name = re.split(r"[\\/]", exe)[-1].lower()
    return [exe, "-new-window" if name.startswith("firefox") else "--new-window", url]


def default_browser_exe() -> str:
    """The default browser's exe from the registry, else Edge (always on Windows 10/11)."""
    try:
        import winreg
        k = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, k) as key:
            prog = winreg.QueryValueEx(key, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog + r"\shell\open\command") as key:
            exe = exe_from_command(winreg.QueryValueEx(key, "")[0])
        if exe and os.path.exists(exe):
            return exe
    except OSError:
        pass
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        p = os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
        if base and os.path.exists(p):
            return p
    return ""


def open_new_window(url: str) -> bool:
    if not re.match(r"^https?://", url, re.I):
        return False
    exe = default_browser_exe()
    if not exe:
        return open_url(url)
    try:
        subprocess.Popen(new_window_args(exe, url), creationflags=CREATE_NO_WINDOW)
        return True
    except OSError:
        return open_url(url)
