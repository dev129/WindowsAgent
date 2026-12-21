"""0.10 background mode (idea from Freefall): act through UI Automation so his mouse pointer stays
where it is. Pure decisions here (tested on Linux); uia.py does the Windows calls."""
from __future__ import annotations

from typing import Callable

MODES = ("background", "drive")
CLICK_PATTERNS = ("invoke", "toggle", "selection_item", "expand")
# Browsers' web pages: SetValue may not reach the page's own script (React forms), so type for real.
BROWSER_PROCS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe",
                 "msedgewebview2.exe"}
MAX_VALUE_LEN = 5000
PREFETCH_MAX_AGE = 20.0  # seconds; typing a command in the bar can take this long


def norm_mode(mode: str) -> str:
    return mode if mode in MODES else "background"


def click_plan(patterns, button: str, double: bool, mode: str, retry: bool = False) -> str:
    """"pattern" (no pointer) or "mouse"."""
    if norm_mode(mode) != "background" or retry or button != "left" or double:
        return "mouse"
    return "pattern" if any(p in (patterns or ()) for p in CLICK_PATTERNS) else "mouse"


def type_plan(*, mode: str, patterns, ctype: str, editable: bool, secret: bool, process: str,
              text: str, enter: bool, retry: bool = False) -> str:
    """"value" (SetValue, no keyboard, no focus change) or "keys"."""
    if norm_mode(mode) != "background" or retry or enter or secret or not editable:
        return "keys"
    if "value" not in (patterns or ()) or ctype not in ("Edit", "ComboBox"):
        return "keys"
    if (process or "").lower() in BROWSER_PROCS or len(text or "") > MAX_VALUE_LEN:
        return "keys"
    return "value"


def value_matches(expected: str, got) -> bool:
    """Read-back check after SetValue (Edit controls may store \\r\\n)."""
    if got is None:
        return False
    a = str(expected).replace("\r\n", "\n").rstrip()
    b = str(got).replace("\r\n", "\n").rstrip()
    return a == b


def prefetch_usable(pre, now: float, hwnd: int, title: str, rect, max_age: float = PREFETCH_MAX_AGE) -> bool:
    """pre = (taken_at, hwnd, title, rect, screen). Use it only for the same window, unchanged, recent."""
    if not pre:
        return False
    t, h, ti, r, s = pre
    return s is not None and h == hwnd and ti == title and tuple(r) == tuple(rect) and 0 <= now - t <= max_age


class KeepPointer:
    """Background mode's real-mouse fallback: put the pointer back where he left it."""

    def __init__(self, active: bool, get: Callable[[], tuple[int, int]], put: Callable[[int, int], None]):
        self.active, self.get, self.put = active, get, put
        self.pos = None

    def __enter__(self):
        if self.active:
            try:
                self.pos = self.get()
            except Exception:
                self.pos = None
        return self

    def __exit__(self, *exc):
        if self.active and self.pos is not None:
            try:
                self.put(*self.pos)
            except Exception:
                pass
        return False
