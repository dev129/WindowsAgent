"""AI cursor (0.9, OpenUltron idea): a calm blue ring flies to the spot Friday is about to click or
type in, so he can see what it is doing. The window is click-through, never takes focus and is
hidden from screenshots and from Friday's own screen reading. Pure path maths here; the wx window is
below and is used on the GUI thread only."""
from __future__ import annotations

import time

SIZE = 56  # px, the ring window
KEY = (255, 0, 255)
COLOR = (77, 171, 247)  # calm blue (HUD accent)
COLOR_TYPE = (99, 230, 190)  # teal while typing


def path(start: tuple[int, int] | None, end: tuple[int, int], steps: int = 8) -> list[tuple[int, int]]:
    """Ease-out points from start to end (just `end` when there is no start or it is far off-screen)."""
    if start is None or steps <= 1:
        return [end]
    (x0, y0), (x1, y1) = start, end
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        e = 1 - (1 - t) ** 3
        out.append((round(x0 + (x1 - x0) * e), round(y0 + (y1 - y0) * e)))
    return out


def center(rect: tuple[int, int, int, int]) -> tuple[int, int]:
    l, t, r, b = rect
    return (l + r) // 2, (t + b) // 2


class AiCursor:  # pragma: no cover - Windows + wx
    def __init__(self):
        import wx
        self.wx = wx
        self.frame = None
        self.pos: tuple[int, int] | None = None
        self.kind = "click"
        self.timer = wx.CallLater(900, self.hide)
        self.timer.Stop()
        self.anim: list[tuple[int, int]] = []
        self.anim_timer = wx.Timer()
        self.anim_timer.Bind(wx.EVT_TIMER, self._step)

    def _make(self):
        wx = self.wx
        from . import winapi as W
        f = wx.Frame(None, title="Friday cursor", size=(SIZE, SIZE),
                     style=wx.FRAME_NO_TASKBAR | wx.STAY_ON_TOP | wx.BORDER_NONE)
        f.SetBackgroundColour(wx.Colour(*KEY))
        f.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        f.Bind(wx.EVT_PAINT, self._paint)
        W.make_click_through(f.GetHandle(), KEY)
        W.exclude_from_capture(f.GetHandle())
        self.frame = f

    def point(self, x: int, y: int, kind: str = "click") -> None:
        if self.frame is None:
            self._make()
        self.kind = kind
        self.anim = path(self.pos if self.frame.IsShown() else None, (x, y))
        self._move(self.anim.pop(0))
        self.frame.ShowWithoutActivating()
        if self.anim:
            self.anim_timer.Start(16)
        self.timer.Start(1400)

    def _step(self, _e):
        if not self.anim:
            self.anim_timer.Stop()
            return
        self._move(self.anim.pop(0))

    def _move(self, p: tuple[int, int]) -> None:
        self.pos = p
        self.frame.SetPosition((p[0] - SIZE // 2, p[1] - SIZE // 2))
        self.frame.Refresh()

    def hide(self) -> None:
        self.anim_timer.Stop()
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
        col = wx.Colour(*(COLOR_TYPE if self.kind == "type" else COLOR))
        c = SIZE // 2
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        dc.SetPen(wx.Pen(col, 4))
        dc.DrawCircle(c, c, c - 6)
        dc.SetPen(wx.Pen(col, 1))
        dc.DrawCircle(c, c, c - 1)
        dc.SetBrush(wx.Brush(col))
        dc.SetPen(wx.Pen(col, 1))
        dc.DrawCircle(c, c, 5)


def show_and_wait(show, x: int, y: int, kind: str, wait: float = 0.28, sleep=time.sleep) -> None:
    """Called from the agent thread: draw on the GUI thread, then give his eyes a moment."""
    try:
        show(x, y, kind)
    except Exception:
        return
    sleep(wait)
