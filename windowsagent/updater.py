"""Automatic updates from the public releases repo (dev129/WindowsAgent-releases, zips only).

Two kinds:
- app update: only the app/windowsagent folder changes (small zip), swapped in place.
- full update: when the new version needs new libraries (latest.json "requires"), the whole portable
  folder (Python + libraries + app) is downloaded, checked by SHA-256, unpacked next to the current
  one, and a small script swaps the folders after the app exits and starts the new one.
Settings, API keys, memory and reminders live in %APPDATA%\\WindowsAgent, so they survive both.

latest.json: {"version": "0.1.1", "app_zip": "https://.../WindowsAgent-app-0.1.1.zip",
              "sha256": "<hex>", "notes": "..."}"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import VERSION

ALLOWED_HOSTS = ("raw.githubusercontent.com", "github.com", "objects.githubusercontent.com")


def _v(s: str) -> tuple:
    out = []
    for part in s.strip().lstrip("v").split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


def _get(url: str, limit: int = 50_000_000) -> bytes:  # noqa: D401
    from urllib.parse import urlsplit
    host = (urlsplit(url).hostname or "").lower()
    if urlsplit(url).scheme != "https" or host not in ALLOWED_HOSTS:
        raise ValueError(f"Refusing to download from {host or url}")
    req = urllib.request.Request(url, headers={"User-Agent": "Friday-updater"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Download too large")
    return data


def check(url: str) -> dict | None:
    """Returns latest.json if it is newer than this version, else None. Raises on network errors."""
    info = json.loads(_get(url, 100_000).decode("utf-8"))
    if _v(str(info.get("version", "0"))) > _v(VERSION):
        return info
    return None


def check_any(urls: list[str], get=None) -> dict | None:
    """Tries each latest.json URL in order; the first one that answers decides. Raises the last error
    if none answers (for example while a repo is private)."""
    err: Exception | None = None
    for u in urls:
        try:
            return check(u) if get is None else get(u)
        except Exception as e:  # noqa: BLE001 - 404 / offline: try the next
            err = e
    if err is not None:
        raise err
    return None


def app_root() -> Path:
    """Folder that holds the windowsagent package (…/WindowsAgent/app)."""
    return Path(__file__).resolve().parent.parent


def missing_requirements(info: dict) -> list[str]:
    """Libraries the new version needs that this bundled Python doesn't have (then only the full
    portable zip can update it)."""
    import importlib.util
    out = []
    for mod in info.get("requires") or []:
        try:
            if importlib.util.find_spec(str(mod)) is None:
                out.append(str(mod))
        except (ImportError, ValueError):
            out.append(str(mod))
    return out


def needs_full(info: dict) -> bool:
    return bool(info.get("full")) or bool(missing_requirements(info))


def portable_root() -> Path:
    """The portable folder (…/WindowsAgent) that holds python/ and app/."""
    return app_root().parent


def can_full_update() -> bool:
    top = portable_root()
    return not getattr(sys, "frozen", False) and (top / "python").is_dir() and (top / "app" / "run.pyw").exists()


ZIP_TOPS = ("Rovy/", "Friday/", "WindowsAgent/")  # 0.6.0-0.12 zips use Rovy/ (kept so 0.11 can update), older WindowsAgent/


def zip_top(names: list[str]) -> str:
    for t in ZIP_TOPS:
        if names and names[0].startswith(t):
            return t
    raise ValueError("Unexpected file in update; not installed.")


def check_zip_names(names: list[str], top: str | None = None) -> None:
    top = top or zip_top(names)
    for n in names:
        if n.startswith("/") or "\\" in n or ".." in Path(n).parts or not n.startswith(top):
            raise ValueError("Unexpected file in update; not installed.")
    if top + "app/run.pyw" not in names or not any(n.startswith(top + "python/") for n in names):
        raise ValueError("Update file is incomplete; not installed.")


def swap_script(pid: int, top: Path, stage: Path, inner: str = "WindowsAgent") -> str:
    """Windows batch file: wait for this app to exit, swap folders, start the new version.
    Rolls back if the new folder can't be moved in."""
    old = top.with_name(top.name + ".old")
    return "\r\n".join([
        "@echo off",
        "chcp 65001 >nul",  # the script is UTF-8, so folder names with non-English letters work
        ":wait",
        f'tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul && (timeout /t 1 /nobreak >nul & goto wait)',
        f'if exist "{old}" rmdir /s /q "{old}"',
        f'move "{top}" "{old}" >nul || goto fail',
        f'move "{stage / inner}" "{top}" >nul || (move "{old}" "{top}" >nul & goto fail)',
        f'start "" "{top / "python" / "pythonw.exe"}" "{top / "app" / "run.pyw"}"',
        f'rmdir /s /q "{old}"',
        f'rmdir /s /q "{stage}"',
        "exit /b 0",
        ":fail",
        f'start "" "{top / "python" / "pythonw.exe"}" "{top / "app" / "run.pyw"}"',
        "exit /b 1",
        "",
    ])


def prepare_full(info: dict) -> Path:
    """Downloads and unpacks the full portable zip next to the current folder. Returns the swap
    script's path; the caller runs it and exits."""
    data = _get(str(info["portable_zip"]), limit=200_000_000)
    want = str(info.get("portable_sha256", "")).lower()
    if not want or hashlib.sha256(data).hexdigest() != want:
        raise ValueError("Update file failed its checksum; not installed.")
    zf = zipfile.ZipFile(io.BytesIO(data))
    inner = zip_top(zf.namelist())
    check_zip_names(zf.namelist(), inner)
    top = portable_root()
    stage = top.with_name(top.name + ".new")
    if stage.exists():
        shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    zf.extractall(stage)
    script = Path(tempfile.gettempdir()) / "Friday-update.cmd"
    script.write_text(swap_script(os.getpid(), top, stage, inner.rstrip("/")), "utf-8")
    return script


INSTALLER_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{A2176810-681A-4760-BFA5-7280AF1347B0}_is1"


def sync_installed_version(v: str, root: Path | None = None) -> bool:
    """When Friday was installed with the installer (or winget), keep the version that Windows and winget see
    equal to the running one after a self-update, so `winget upgrade` doesn't offer the same version again."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INSTALLER_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            loc = str(winreg.QueryValueEx(k, "InstallLocation")[0])
            here = (root or portable_root()).resolve()
            if not loc or Path(loc).resolve() != here:
                return False  # another copy (e.g. the portable zip) updated itself: not the installed one
            winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, v)
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Friday")
        return True
    except OSError:
        return False


def can_self_update() -> bool:
    return not getattr(sys, "frozen", False) and (app_root() / "run.pyw").exists()


def apply(info: dict) -> str:
    """Downloads and installs. Returns the new version. The caller restarts the app."""
    data = _get(str(info["app_zip"]))
    want = str(info.get("sha256", "")).lower()
    if not want or hashlib.sha256(data).hexdigest() != want:
        raise ValueError("Update file failed its checksum; not installed.")
    zf = zipfile.ZipFile(io.BytesIO(data))
    for n in zf.namelist():
        if n.startswith("/") or ".." in Path(n).parts or not n.startswith("windowsagent/"):
            raise ValueError("Unexpected file in update; not installed.")
    root = app_root()
    stage = Path(tempfile.mkdtemp(prefix="wa-update-", dir=root))
    zf.extractall(stage)
    pkg, old = root / "windowsagent", root / "windowsagent.old"
    if old.exists():
        shutil.rmtree(old, ignore_errors=True)
    os.replace(pkg, old)
    try:
        os.replace(stage / "windowsagent", pkg)
    except OSError:
        os.replace(old, pkg)  # roll back
        raise
    shutil.rmtree(stage, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    sync_installed_version(str(info["version"]))
    return str(info["version"])
