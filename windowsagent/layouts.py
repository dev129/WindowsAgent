"""Window layouts (Jiwa idea): "Chrome aur Notepad side by side", tile 3-4 windows, swap sides, undo.
plan() is pure geometry; WindowArranger works through a small backend (winapi on Windows, a fake in tests)."""
from __future__ import annotations

from typing import Protocol

from . import safety

KINDS = ("side_by_side", "tile", "left", "right", "maximize")

# spoken name -> process names / title words
ALIASES = {
    "chrome": ["chrome.exe"], "google chrome": ["chrome.exe"], "edge": ["msedge.exe"],
    "microsoft edge": ["msedge.exe"], "firefox": ["firefox.exe"], "brave": ["brave.exe"],
    "notepad": ["notepad.exe"], "file explorer": ["explorer.exe"], "explorer": ["explorer.exe"],
    "files": ["explorer.exe"], "vs code": ["code.exe"], "vscode": ["code.exe"], "code": ["code.exe"],
    "word": ["winword.exe"], "excel": ["excel.exe"], "powerpoint": ["powerpnt.exe"], "ppt": ["powerpnt.exe"],
    "paint": ["mspaint.exe"], "calculator": ["calculatorapp.exe", "calculator.exe"],
    "whatsapp": ["whatsapp.exe", "whatsapp.root.exe"], "spotify": ["spotify.exe"], "telegram": ["telegram.exe"],
    "terminal": ["windowsterminal.exe"], "cmd": ["cmd.exe", "windowsterminal.exe"],
    "onenote": ["onenote.exe", "onenoteim.exe"], "teams": ["ms-teams.exe", "teams.exe"],
    "settings": ["systemsettings.exe"], "vlc": ["vlc.exe"], "pdf": ["acrord32.exe", "acrobat.exe", "msedge.exe"],
}


def plan(kind: str, n: int, work: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    """Target rectangles (left, top, width, height) for n windows in the work area (l, t, r, b)."""
    l, t, r, b = work
    w, h = r - l, b - t
    half = w // 2
    if kind == "maximize" or n == 1 and kind in ("side_by_side", "tile"):
        return [(l, t, w, h)] * max(1, n)
    if kind == "left":
        return [(l, t, half, h)] * max(1, n)
    if kind == "right":
        return [(l + half, t, w - half, h)] * max(1, n)
    if n == 2:
        return [(l, t, half, h), (l + half, t, w - half, h)]
    if n == 3:
        c = w // 3
        return [(l, t, c, h), (l + c, t, c, h), (l + 2 * c, t, w - 2 * c, h)]
    if n == 4:
        hh = h // 2
        return [(l, t, half, hh), (l + half, t, w - half, hh),
                (l, t + hh, half, h - hh), (l + half, t + hh, w - half, h - hh)]
    raise ValueError("Layouts take 1 to 4 windows.")


class Backend(Protocol):
    def windows(self) -> list[tuple[int, str, str]]: ...  # (hwnd, title, process) front first
    def work_area(self, hwnd: int) -> tuple[int, int, int, int]: ...
    def get_rect(self, hwnd: int) -> tuple[int, int, int, int]: ...  # visible (l, t, r, b)
    def is_maximized(self, hwnd: int) -> bool: ...
    def place(self, hwnd: int, l: int, t: int, w: int, h: int) -> bool: ...  # visible rect
    def maximize(self, hwnd: int) -> bool: ...
    # optional (0.4.0): monitors() -> work areas; minimize / restore / close(hwnd) -> bool


FRONT_WORDS = {"", "ye", "yeh", "is", "iss", "this", "window", "ye window", "yeh window", "is window", "iss window",
               "this window", "current window", "abhi wali window", "wo", "woh", "it"}


def next_monitor_rect(rect, cur, tgt):
    """Same relative place and size on the other display (l, t, r, b in; l, t, w, h out)."""
    l, t, r, b = rect
    cl, ct, cr, cb = cur
    tl, tt, tr, tb = tgt
    sx, sy = (tr - tl) / max(1, cr - cl), (tb - tt) / max(1, cb - ct)
    w, h = min(tr - tl, round((r - l) * sx)), min(tb - tt, round((b - t) * sy))
    x = tl + round((l - cl) * sx)
    y = tt + round((t - ct) * sy)
    x = max(tl, min(x, tr - w))
    y = max(tt, min(y, tb - h))
    return x, y, w, h


def _matches(name: str, title: str, proc: str) -> bool:
    n = " ".join(name.lower().split())
    procs = ALIASES.get(n)
    if procs and proc.lower() in procs:
        return True
    if not procs and (n.replace(" ", "") + ".exe") == proc.lower():
        return True
    return n in title.lower()


class WindowArranger:
    def __init__(self, backend: Backend):
        self.b = backend
        self.undo_stack: list[list[tuple[int, tuple[int, int, int, int], bool]]] = []
        self.last: list[int] = []
        self.last_kind = ""
        self.last_minimized: int | None = None

    def resolve(self, names: list[str]) -> tuple[list[int], list[str]]:
        """Each name -> a distinct open window (front-most first). Returns (hwnds, missing names)."""
        wins = [w for w in self.b.windows() if not safety.is_hard_process(w[2])
                and not safety.HARD_TITLE_WORDS.search(w[1] or "")]
        used: set[int] = set()
        out, missing = [], []
        for name in names:
            hit = next((h for h, ttl, proc in wins if h not in used and _matches(name, ttl, proc)), None)
            if hit is None:
                missing.append(name)
            else:
                used.add(hit)
                out.append(hit)
        return out, missing

    def arrange(self, targets: list, kind: str) -> str:
        """targets: app names (str) or window ids (int). Returns a short Hinglish reply."""
        if kind not in KINDS:
            return f"Layout '{kind}' nahi pata. Ye chalte hain: {', '.join(KINDS)}."
        names = [t for t in targets if isinstance(t, str) and t.strip()]
        ids = [int(t) for t in targets if isinstance(t, int)]
        if names:
            hwnds, missing = self.resolve(names)
            if missing:
                return "Ye window khuli nahi mili: " + ", ".join(missing) + ". Pehle kholo, phir layout lagaunga."
        else:
            known = {w[0] for w in self.b.windows()}
            if any(i not in known for i in ids):
                return "Kuch window ids ab khule nahi hain. list_windows se naye ids lo."
            hwnds = ids
        if not hwnds:
            return "Kaunsi windows lagani hain, naam batao."
        if kind == "side_by_side" and len(hwnds) != 2:
            kind = "tile"
        if len(hwnds) > 4:
            return "Ek saath 4 tak windows laga sakta hoon."
        work = self.b.work_area(hwnds[0])
        rects = plan(kind, len(hwnds), work)
        self.undo_stack.append([(h, self.b.get_rect(h), self.b.is_maximized(h)) for h in hwnds])
        self.undo_stack = self.undo_stack[-10:]
        ok = all([self.b.maximize(h) if kind == "maximize" else self.b.place(h, *rc)
                  for h, rc in zip(hwnds, rects)])
        self.last, self.last_kind = hwnds, kind
        word = {"side_by_side": "side by side laga di", "tile": "tile kar di", "left": "left mein laga di",
                "right": "right mein laga di", "maximize": "badi kar di"}[kind]
        return f"Windows {word}." + ("" if ok else " (Koi window hil nahi payi, shayad admin app hai.)")

    def _target(self, name: str) -> int | None:
        n = " ".join((name or "").lower().split())
        if n in FRONT_WORDS:
            wins = [w for w in self.b.windows() if not safety.is_hard_process(w[2])
                    and not safety.HARD_TITLE_WORDS.search(w[1] or "")]
            return wins[0][0] if wins else None
        hwnds, _missing = self.resolve([n])
        return hwnds[0] if hwnds else None

    def window_action(self, action: str, name: str = "") -> str | None:
        """minimize / restore / close / next_monitor on one window (front window if no name).
        Returns None when a named app isn't open, so the AI loop can take over."""
        if action == "restore" and (name or "").lower().strip() in FRONT_WORDS and self.last_minimized:
            h = self.last_minimized
        else:
            h = self._target(name)
        if h is None:
            return None if name and name.lower().strip() not in FRONT_WORDS else "Koi window khuli nahi mili."
        if action == "minimize":
            self.b.minimize(h)
            self.last_minimized = h
            return "Window chhoti (minimize) kar di. Wapas chahiye toh bolo: window wapas lao."
        if action == "restore":
            self.b.restore(h)
            return "Window wapas le aaya."
        if action == "close":
            self.b.close(h)
            return "Window band kar di."
        if action == "next_monitor":
            return self.to_next_monitor(h)
        return f"'{action}' nahi pata."

    def to_next_monitor(self, h: int) -> str:
        mons = list(self.b.monitors()) if hasattr(self.b, "monitors") else []
        if len(mons) < 2:
            return "Abhi ek hi screen judi hai, dusri screen nahi mili."
        cur = self.b.work_area(h)
        i = mons.index(cur) if cur in mons else 0
        tgt = mons[(i + 1) % len(mons)]
        was_max = self.b.is_maximized(h)
        rect = self.b.get_rect(h)
        self.undo_stack.append([(h, rect, was_max)])
        self.b.place(h, *next_monitor_rect(rect, cur, tgt))
        if was_max:
            self.b.maximize(h)
        return f"Window screen {(i + 1) % len(mons) + 1} pe bhej di."

    def open_grid(self, open_window, urls: list[str], sleep, clock, timeout: float = 12.0) -> str:
        """Opens each URL in its own new browser window, then tiles those windows (2-4)."""
        if not 2 <= len(urls) <= 4:
            return "Grid ke liye 2 se 4 sites batao."
        before = {w[0] for w in self.b.windows()}
        for u in urls:
            if not open_window(u):
                return "Browser nahi khul paaya."
            sleep(0.7)
        end = clock() + timeout
        new: list[int] = []
        while clock() < end:
            new = [w[0] for w in self.b.windows() if w[0] not in before]
            if len(new) >= len(urls):
                break
            sleep(0.3)
        new = list(reversed(new))[:len(urls)]  # windows() is front first: reverse = order opened
        if not new:
            return "Sites khul gayi par alag windows nahi bani (browser ne tabs mein kholi hongi)."
        if len(new) == 1:
            self.arrange(new, "maximize")
            return "Sirf ek nayi window bani, baaki tabs mein khuli hongi."
        msg = self.arrange(new, "side_by_side" if len(new) == 2 else "tile")
        return msg if len(new) == len(urls) else msg + f" ({len(urls) - len(new)} site tab mein khuli.)"

    def swap(self) -> str:
        if len(self.last) != 2 or self.last_kind not in ("side_by_side", "tile"):
            return "Swap ke liye pehle do windows side by side lagao."
        return self.arrange(list(reversed(self.last)), "side_by_side")

    def undo(self) -> str:
        if not self.undo_stack:
            return "Undo karne ke liye koi layout nahi hai."
        known = {w[0] for w in self.b.windows()}
        for h, (l, t, r, b), was_max in self.undo_stack.pop():
            if h not in known:
                continue
            if was_max:
                self.b.maximize(h)
            else:
                self.b.place(h, l, t, r - l, b - t)
        self.last, self.last_kind = [], ""
        return "Pehle jaisa kar diya."
