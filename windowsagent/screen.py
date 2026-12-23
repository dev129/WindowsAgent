"""What one read of the target window looks like. Pure Python (no Windows imports)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from . import safety

MAX_LABEL = 120
MAX_VALUE = 160

# UI Automation control type ids -> short names
CONTROL_TYPES = {
    50000: "Button", 50001: "Calendar", 50002: "CheckBox", 50003: "ComboBox", 50004: "Edit",
    50005: "Link", 50006: "Image", 50007: "ListItem", 50008: "List", 50009: "Menu",
    50010: "MenuBar", 50011: "MenuItem", 50012: "ProgressBar", 50013: "RadioButton",
    50014: "ScrollBar", 50015: "Slider", 50016: "Spinner", 50017: "StatusBar", 50018: "Tab",
    50019: "TabItem", 50020: "Text", 50021: "ToolBar", 50022: "ToolTip", 50023: "Tree",
    50024: "TreeItem", 50025: "Custom", 50026: "Group", 50027: "Thumb", 50028: "DataGrid",
    50029: "DataItem", 50030: "Document", 50031: "SplitButton", 50032: "Window", 50033: "Pane",
    50034: "Header", 50035: "HeaderItem", 50036: "Table", 50037: "TitleBar", 50038: "Separator",
    50039: "SemanticZoom", 50040: "AppBar",
}
# Containers that only clutter the list when they have no name.
SKIP_UNNAMED = {"Pane", "Group", "Custom", "Window", "Separator", "ScrollBar", "Thumb", "TitleBar",
                "ToolBar", "StatusBar", "MenuBar", "Header", "Table", "DataGrid", "Tree", "List",
                "Tab", "Menu", "Image", "Text", "Document"}
INTERACTIVE = {"Button", "CheckBox", "ComboBox", "Edit", "Link", "ListItem", "MenuItem",
               "RadioButton", "Slider", "Spinner", "TabItem", "TreeItem", "SplitButton",
               "DataItem", "HeaderItem"}


@dataclass
class UiElement:
    id: int
    ctype: str
    name: str = ""
    value: str = ""
    automation_id: str = ""
    help_text: str = ""
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)  # screen px: left, top, right, bottom
    enabled: bool = True
    focused: bool = False
    focusable: bool = False
    is_password: bool = False
    editable: bool = False
    checked: bool | None = None
    selected: bool | None = None
    expanded: bool | None = None
    patterns: frozenset = frozenset()  # e.g. {"invoke", "value", "toggle", ...}
    is_secret: bool = False
    ref: Any = None  # live UIA element on Windows; None in tests

    @property
    def label(self) -> str:
        return (self.name or self.help_text or self.automation_id or "").strip()

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.rect
        return (l + r) // 2, (t + b) // 2

    def contains(self, x: int, y: int) -> bool:
        l, t, r, b = self.rect
        return l <= x < r and t <= y < b


@dataclass
class Screen:
    process: str  # e.g. "chrome.exe"
    app_label: str  # e.g. "Google Chrome"
    title: str
    hwnd: int
    rect: tuple[int, int, int, int]  # window rect, screen px
    elements: list[UiElement] = field(default_factory=list)
    url: str = ""
    own_app: bool = False
    truncated: int = 0  # elements left out because of the cap
    scale: float = 1.0  # view px per screen px

    # ---- derived flags (computed once in finalize) ----
    has_password_field: bool = False
    has_secret_field: bool = False
    has_editable: bool = False
    raw_text: str = ""

    def finalize(self, view_max: int = 1280) -> "Screen":
        l, t, r, b = self.rect
        w, h = max(1, r - l), max(1, b - t)
        self.scale = min(1.0, view_max / max(w, h))
        for el in self.elements:
            el.is_secret = safety.is_secret_field(
                el.is_password, el.editable, " ".join([el.name, el.automation_id, el.help_text]))
            if el.is_password:
                self.has_password_field = True
            if el.is_secret:
                self.has_secret_field = True
            if el.editable:
                self.has_editable = True
        self.raw_text = "\n".join([self.title] + [f"{e.name} {e.value}" for e in self.elements])
        return self

    # ---- coordinates ----
    def to_view(self, x: int, y: int) -> tuple[int, int]:
        return round((x - self.rect[0]) * self.scale), round((y - self.rect[1]) * self.scale)

    def to_screen(self, vx: int, vy: int) -> tuple[int, int]:
        return round(self.rect[0] + vx / self.scale), round(self.rect[1] + vy / self.scale)

    @property
    def view_size(self) -> tuple[int, int]:
        l, t, r, b = self.rect
        return round((r - l) * self.scale), round((b - t) * self.scale)

    def element(self, eid: int) -> UiElement | None:
        if eid <= 0:
            return None
        for e in self.elements:
            if e.id == eid:
                return e
        return None

    def elements_at_view(self, vx: int, vy: int) -> list[UiElement]:
        x, y = self.to_screen(vx, vy)
        hits = [e for e in self.elements if e.contains(x, y)]
        # smallest first = most specific
        hits.sort(key=lambda e: (e.rect[2] - e.rect[0]) * (e.rect[3] - e.rect[1]))
        return hits

    def focused_element(self) -> UiElement | None:
        for e in self.elements:
            if e.focused:
                return e
        return None

    # ---- prompt text ----
    def to_prompt_text(self) -> str:
        vw, vh = self.view_size
        head = [f'App: {self.app_label} ({self.process})', f'Window: "{safety.mask_secrets(self.title)}"']
        if self.url:
            head.append(f"URL: {safety.mask_secrets(self.url)}")
        head.append(f"View size: {vw}x{vh} (coordinates below are in this view)")
        lines, dropped = compact_lines(self, [(e, self._line(e)) for e in self.elements])
        if dropped:
            lines.append(f"({dropped} repeated or off-window items left out)")
        if self.truncated:
            lines.append(f"(+{self.truncated} more elements not listed; scroll or use a more specific step)")
        if not lines:
            lines.append("(no readable elements; try wait, read_screen, or turn on screenshots in Settings)")
        return "<screen>\n" + "\n".join(head) + "\n" + "\n".join(lines) + "\n</screen>"

    def _line(self, e: UiElement) -> str:
        cx, cy = self.to_view(*e.center)
        name = safety.mask_secrets(e.name)[:MAX_LABEL]
        parts = [f"[{e.id}] {e.ctype}"]
        if name:
            parts.append(f'"{name}"')
        elif e.automation_id and e.ctype in INTERACTIVE:
            parts.append(f"id={e.automation_id[:40]}")
        if e.is_password:
            parts.append("[hidden password field]")
        elif e.is_secret:
            parts.append("[hidden sensitive field]")
        elif e.value and e.value != e.name:
            parts.append(f'value="{safety.mask_secrets(e.value)[:MAX_VALUE]}"')
        flags = []
        if e.editable:
            flags.append("editable")
        if e.focused:
            flags.append("focused")
        if not e.enabled:
            flags.append("disabled")
        if e.checked is not None:
            flags.append("checked" if e.checked else "unchecked")
        if e.selected:
            flags.append("selected")
        if e.expanded is not None:
            flags.append("expanded" if e.expanded else "collapsed")
        if flags:
            parts.append(" ".join(flags))
        parts.append(f"({cx},{cy})")
        return " ".join(parts)


def keep_element(ctype: str, name: str, value: str, focusable: bool, patterns: frozenset, rect) -> bool:
    """Filter for the flattened list: drop unnamed containers and zero-size items."""
    l, t, r, b = rect
    if r - l < 2 or b - t < 2:
        return False
    if ctype in INTERACTIVE:
        return True
    if name.strip() or value.strip():
        return ctype not in {"Separator", "ScrollBar", "Thumb"}
    if ctype in SKIP_UNNAMED:
        return bool(patterns & {"invoke", "toggle", "selection_item"})
    return focusable


# 1.0 (idea from OmniRoute): send Gemini a shorter screen. Buttons, fields and focused items are never dropped;
# only very long lists are cut (with a "scroll to see them" line).
LIST_RUN_MAX = 40     # longest run of list rows kept as is
TEXT_LABEL_MAX = 80   # plain Text gets a shorter label than buttons/fields


CONTAINERS = {"Pane", "Group", "Window", "ToolBar", "Tab", "Tree", "List", "StatusBar", "MenuBar", "Header", "Table",
              "DataGrid", "Custom", "Document", "TitleBar", "AppBar", "SemanticZoom"}
WINDOW_VERBS = re.compile(r"^(Minimi[sz]e|Maximi[sz]e|Restore(?: Down)?|Close)(?: (.+))?$")


def _window_button(name: str, title: str) -> bool:
    m = WINDOW_VERBS.match(name.strip())
    return bool(m) and (not m.group(2) or m.group(2).lower() in (title or "").lower())


def _short_url(u: str) -> str:
    u = re.sub(r"^https?://(?:www\.)?", "", u.strip())
    u = u.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    return u if len(u) <= 60 else u[:57] + "…"


def _off_window(screen: "Screen", e: UiElement) -> bool:
    l, t, r, b = e.rect
    wl, wt, wr, wb = screen.rect
    return r <= wl or l >= wr or b <= wt or t >= wb


def compact_lines(screen: "Screen", items: list[tuple[UiElement, str]]) -> tuple[list[str], int]:
    """Drops (a) elements entirely outside the window, (b) plain Text/Image that only repeats the name of the
    interactive element it sits inside, (c) exact repeats of a non-interactive line, and cuts long runs of
    list rows. Focused, editable and interactive elements are always kept. Returns (lines, dropped)."""
    out: list[str] = []
    dropped = 0
    seen_plain: set[tuple[str, str, str]] = set()
    interactive = [e for e, _ in items if e.ctype in INTERACTIVE]
    run_kind, run_len, run_cut = "", 0, 0
    wl, wt, wr, wb = screen.rect
    for e, line in items:
        keep_always = e.focused or e.editable or e.ctype in INTERACTIVE
        # named frames (Pane "System32", Group "View Modes", ToolBar "App bar"): nothing to act on, the items
        # inside are listed anyway (measured on real Explorer/Settings/Edge in CI)
        if e.ctype in CONTAINERS and not e.focused and not (e.patterns & {"invoke", "toggle", "selection_item", "value"}):
            dropped += 1
            continue
        # the window's own Minimize/Maximize/Restore/Close buttons: window_action does these
        if e.ctype == "Button" and e.rect[1] - wt < 45 and _window_button(e.name or "", screen.title):
            dropped += 1
            continue
        if e.ctype == "Link" and e.value and e.value != e.name:
            short = _short_url(e.value)
            if short != e.value:
                line = line.replace(f'value="{safety.mask_secrets(e.value)[:MAX_VALUE]}"', f'value="{safety.mask_secrets(short)}"', 1)
        if not keep_always and _off_window(screen, e):
            dropped += 1
            continue
        if not keep_always and e.ctype in ("Text", "Image") and e.name:
            nm = e.name.strip().lower()
            inside = any(i.name.strip().lower() == nm and i.rect[0] <= e.rect[0] and i.rect[1] <= e.rect[1]
                         and i.rect[2] >= e.rect[2] and i.rect[3] >= e.rect[3] for i in interactive)
            if inside:
                dropped += 1
                continue
            key = (e.ctype, nm, (e.value or "").strip().lower())
            if key in seen_plain:
                dropped += 1
                continue
            seen_plain.add(key)
            if len(e.name) > TEXT_LABEL_MAX:
                line = line.replace(safety.mask_secrets(e.name)[:MAX_LABEL], safety.mask_secrets(e.name)[:TEXT_LABEL_MAX] + "…", 1)
        if e.ctype in ("ListItem", "DataItem", "TreeItem") and not e.focused and not e.selected:
            if run_kind == e.ctype:
                run_len += 1
            else:
                if run_cut:
                    out.append(f"(+{run_cut} more rows like these; scroll to see them)")
                run_kind, run_len, run_cut = e.ctype, 1, 0
            if run_len > LIST_RUN_MAX:
                run_cut += 1
                continue
        else:
            if run_cut:
                out.append(f"(+{run_cut} more rows like these; scroll to see them)")
            run_kind, run_len, run_cut = "", 0, 0
        out.append(line)
    if run_cut:
        out.append(f"(+{run_cut} more rows like these; scroll to see them)")
    return out, dropped
