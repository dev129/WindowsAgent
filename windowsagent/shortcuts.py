"""Start menu and desktop shortcuts, so Windows Search finds "Friday" (no admin needed:
the Start menu entry goes in your own %APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

NAME = "Friday"
OLD_NAMES = ("WindowsAgent", "Rovy")  # 0.6.0 and 0.12 renames
ICON = Path(__file__).resolve().parent / "assets" / "icon.ico"
DESCRIPTION = "Hinglish voice assistant that works your laptop"


def start_menu_dir() -> Path:
    return Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def _q(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"  # PowerShell single-quoted string


def ps_script(lnk_expr: str, cmd: list[str], icon: Path = ICON) -> str:
    """lnk_expr is a PowerShell expression for the .lnk path."""
    target, args = cmd[0], " ".join(f'"{c}"' for c in cmd[1:])
    return ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut(" + lnk_expr + ");"
            f"$s.TargetPath={_q(target)};$s.Arguments={_q(args)};"
            f"$s.WorkingDirectory={_q(Path(cmd[-1]).parent)};"
            f"$s.IconLocation={_q(str(icon) + ',0')};$s.Description={_q(DESCRIPTION)};$s.Save()")


def _run_ps(script: str, run) -> bool:
    r = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, creationflags=0x08000000 if sys.platform == "win32" else 0)
    return r.returncode == 0


def make(lnk: Path, cmd: list[str], run=subprocess.run) -> bool:
    lnk.parent.mkdir(parents=True, exist_ok=True)
    return _run_ps(ps_script(_q(lnk), cmd), run) and lnk.exists()


def ensure_start_menu(cmd: list[str], settings, run=subprocess.run) -> str | None:
    """Adds or fixes the Start menu entry when the app folder changed. Returns a message when it made one."""
    lnk = start_menu_dir() / f"{NAME}.lnk"
    key = "|".join(cmd)
    if lnk.exists() and settings._get("start_menu_target", "") == key:
        return None
    for old in OLD_NAMES:  # 0.6.0 rename: drop the old entry so search shows one app
        try:
            (start_menu_dir() / f"{old}.lnk").unlink()
        except OSError:
            pass
    if make(lnk, cmd, run):
        settings._set("start_menu_target", key)
        return "Friday ab Start menu aur Windows search mein hai (Win dabao, \"Friday\" likho)."
    return None


def desktop(cmd: list[str], run=subprocess.run) -> bool:
    """On the real Desktop folder (also when OneDrive moved it)."""
    return _run_ps(ps_script(f"[Environment]::GetFolderPath('Desktop')+'\\{NAME}.lnk'", cmd), run)
