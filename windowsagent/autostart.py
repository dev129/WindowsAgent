"""Start with Windows (per user, HKCU Run key, no admin). Off unless the user turns it on.
Starts with --background, so Friday goes straight to the tray."""
from __future__ import annotations

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Friday"
OLD_NAMES = ("WindowsAgent", "Rovy")  # 0.6.0 and 0.12 renames


def cmdline(cmd: list[str]) -> str:
    return " ".join(f'"{c}"' for c in cmd) + " --background"


def _names(k, winreg) -> set[str]:
    out, i = set(), 0
    while True:
        try:
            out.add(winreg.EnumValue(k, i)[0])
        except OSError:
            return out
        i += 1


def is_on() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            names = _names(k, winreg)
        return bool(names & {NAME, *OLD_NAMES})
    except OSError:
        return False


def set_on(on: bool, cmd: list[str]) -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ) as k:
            for old in OLD_NAMES:  # 0.6.0 rename: one entry, called Friday
                try:
                    winreg.DeleteValue(k, old)
                except OSError:
                    pass
            if on:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, cmdline(cmd))
            else:
                try:
                    winreg.DeleteValue(k, NAME)
                except OSError:
                    pass
        return True
    except OSError:
        return False


def migrate(cmd: list[str]) -> None:
    """If 0.5.0 or older was set to start with Windows, keep that, under the new name."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            names = _names(k, winreg)
    except OSError:
        return
    if names & set(OLD_NAMES):
        set_on(True, cmd)
