"""Drawing on the screen (Skydive demo idea): boxes, labels, arrows, ticks and notes over any app.

resolve() is pure: it turns the model's items (an element_id from the latest screen, or view x/y)
into shapes in screen pixels. OverlayWindow (Windows + wx) draws them in a see-through, always-on-top
window that the mouse clicks through, and that is hidden from screenshots and from the agent's own
screen reading. It hides itself before the agent clicks or types, and after a few minutes."""
from __future__ import annotations

from dataclasses import dataclass

from . import safety

KINDS = ("box", "label", "arrow", "circle", "tick", "note")
COLORS = {"red": (230, 40, 40), "green": (20, 170, 60), "blue": (30, 110, 240), "yellow": (250, 200, 0),
          "orange": (255, 130, 0), "purple": (150, 60, 220)}
MAX_ITEMS = 30
KEY = (255, 0, 255)  # transparent colour of the overlay window


@dataclass
class Shape:
    kind: str
    l: int
    t: int
    r: int
    b: int
    text: str
    color: tuple[int, int, int]


def resolve(items, screen) -> tuple[list[Shape], list[str]]:
    """items: [{"kind", "element_id", "x", "y", "text", "color"}]. Returns (shapes, problems)."""
    shapes, problems = [], []
    if not isinstance(items, list):
        return [], ["items must be a list"]
    for n, it in enumerate(items[:MAX_ITEMS], 1):
        if not isinstance(it, dict):
            problems.append(f"item {n}: not an object")
            continue
        kind = str(it.get("kind", "box"))
        if kind not in KINDS:
            problems.append(f"item {n}: unknown kind {kind}")
            continue
        color = COLORS.get(str(it.get("color", "red")), COLORS["red"])
        text = safety.mask_secrets(str(it.get("text") or ""))[:80]
        try:
            eid = int(it.get("element_id") or 0)
            vx, vy = int(it.get("x") or 0), int(it.get("y") or 0)
        except (TypeError, ValueError):
            problems.append(f"item {n}: bad numbers")
            continue
        if eid:
            el = screen.element(eid) if screen is not None else None
            if el is None:
                problems.append(f"item {n}: element {eid} is not on the latest screen")
                continue
            l, t, r, b = el.rect
        else:
            if screen is None:
                problems.append(f"item {n}: no screen to place it on")
                continue
            vw, vh = screen.view_size
            if not (0 <= vx <= vw and 0 <= vy <= vh):
                problems.append(f"item {n}: x/y outside the {vw}x{vh} view")
                continue
            x, y = screen.to_screen(vx, vy)
            l, t, r, b = x - 30, y - 18, x + 30, y + 18
        if kind in ("label", "note") and not text:
            problems.append(f"item {n}: {kind} needs text")
            continue
        shapes.append(Shape(kind, l, t, r, b, text, color))
    if len(items) > MAX_ITEMS:
        problems.append(f"only the first {MAX_ITEMS} items were drawn")
    return shapes, problems


def bounds(shapes: list[Shape], pad: int = 260) -> tuple[int, int, int, int]:
    """Area the overlay window must cover (shapes plus room for labels next to them)."""
    return (min(s.l for s in shapes) - pad, min(s.t for s in shapes) - pad,
            max(s.r for s in shapes) + pad, max(s.b for s in shapes) + pad)


class OverlayWindow:  # pragma: no cover - Windows + wx
    """Create and use on the GUI thread only."""

    def __init__(self, hide_after_s: int = 180):
        import wx
        self.wx = wx
        self.frame = None
        self.shapes: list[Shape] = []
        self.origin = (0, 0)
        self.timer = wx.CallLater(1000, self.clear)
        self.timer.Stop()
        self.hide_after_ms = hide_after_s * 1000

    def _make(self):
        wx = self.wx
        from . import winapi as W
        f = wx.Frame(None, title="WindowsAgent drawing",
                     style=wx.FRAME_NO_TASKBAR | wx.STAY_ON_TOP | wx.BORDER_NONE)
        f.SetBackgroundColour(wx.Colour(*KEY))
        f.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        f.Bind(wx.EVT_PAINT, self._paint)
        W.make_click_through(f.GetHandle(), KEY)
        W.exclude_from_capture(f.GetHandle())
        self.frame = f

    def show(self, shapes: list[Shape]) -> None:
        if not shapes:
            return
        if self.frame is None:
            self._make()
        l, t, r, b = bounds(shapes)
        self.shapes, self.origin = shapes, (l, t)
        self.frame.SetSize(l, t, r - l, b - t)
        self.frame.ShowWithoutActivating()
        self.frame.Refresh()
        self.timer.Start(self.hide_after_ms)

    def clear(self) -> None:
        self.shapes = []
        if self.frame is not None:
            self.frame.Hide()

    @property
    def visible(self) -> bool:
        return bool(self.frame is not None and self.frame.IsShown())

    def _paint(self, _e):
        wx = self.wx
        dc = wx.AutoBufferedPaintDC(self.frame)
        dc.SetBackground(wx.Brush(wx.Colour(*KEY)))
        dc.Clear()
        ox, oy = self.origin
        font = wx.Font(13, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        dc.SetFont(font)
        for s in self.shapes:
            col = wx.Colour(*s.color)
            dc.SetPen(wx.Pen(col, 4))
            dc.SetBrush(wx.TRANSPARENT_BRUSH)
            l, t, r, b = s.l - ox, s.t - oy, s.r - ox, s.b - oy
            cx, cy = (l + r) // 2, (t + b) // 2
            if s.kind == "box":
                dc.DrawRoundedRectangle(l - 4, t - 4, r - l + 8, b - t + 8, 6)
            elif s.kind == "circle":
                dc.DrawEllipse(l - 8, t - 8, r - l + 16, b - t + 16)
            elif s.kind == "arrow":  # from the upper left, pointing at the target
                sx, sy = l - 120, t - 90
                dc.DrawLine(sx, sy, l, t)
                dc.DrawPolygon([wx.Point(l, t), wx.Point(l - 22, t - 6), wx.Point(l - 6, t - 22)])
            elif s.kind == "tick":
                dc.DrawLines([wx.Point(r + 8, cy), wx.Point(r + 18, cy + 12), wx.Point(r + 38, cy - 14)])
            if s.text:
                w, h = dc.GetTextExtent(s.text)
                if s.kind == "arrow":
                    tx, ty = l - 120 - w // 2, t - 90 - h - 6
                elif s.kind == "note":
                    tx, ty = cx - w // 2, cy - h // 2
                else:
                    tx, ty = l, b + 8
                dc.SetBrush(wx.Brush(col))
                dc.SetPen(wx.Pen(col, 1))
                dc.DrawRoundedRectangle(tx - 6, ty - 3, w + 12, h + 6, 5)
                dc.SetTextForeground(wx.Colour(255, 255, 255) if s.color != COLORS["yellow"] else wx.Colour(0, 0, 0))
                dc.DrawText(s.text, tx, ty)
