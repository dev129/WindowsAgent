"""One-click updates: reads latest.json from the GitHub repo, downloads the new app code,
checks its SHA-256 and swaps it in. Only the app/ folder changes; the bundled Python stays.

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


def _get(url: str, limit: int = 50_000_000) -> bytes:
    from urllib.parse import urlsplit
    host = (urlsplit(url).hostname or "").lower()
    if urlsplit(url).scheme != "https" or host not in ALLOWED_HOSTS:
        raise ValueError(f"Refusing to download from {host or url}")
    req = urllib.request.Request(url, headers={"User-Agent": "WindowsAgent-updater"})
    with urllib.request.urlopen(req, timeout=60) as r:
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
    return str(info["version"])
