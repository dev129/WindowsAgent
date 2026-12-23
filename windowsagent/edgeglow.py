"""Edge glow (0.7.0): a thin glowing strip along all four screen edges while Friday listens, thinks,
speaks or works, like Google Assistant. Amber while it waits for his Allow.

Four small layered windows (one per edge) with per-pixel alpha (UpdateLayeredWindow): they never take
clicks or focus, sit above other windows, and are kept out of screenshots. The images are made once per
colour set with Pillow; the animation only changes the overall opacity (a slow breathing pulse), which
is one cheap call per strip, so an i5 with HD 520 doesn't notice it.

strip_images() is pure (tested on Linux); EdgeGlow is Windows + wx only."""
from __future__ import annotations

import math
import sys

PALETTES = {
    "active": ("#4dabf7", "#9775fa", "#f06595", "#ffa94d"),
    "listening": ("#4dabf7", "#74c0fc", "#9775fa", "#3bc9db"),
    "waiting": ("#ffa94d", "#ffd43b", "#ff922b", "#ffc078"),
}


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def colour_at(colours: tuple[str, ...], t: float) -> tuple[int, int, int]:
    """Colour at position t (0..1) on a gradient that loops back to the first colour."""
    cs = [_rgb(c) for c in colours] + [_rgb(colours[0])]
    t = (t % 1.0) * (len(cs) - 1)
    i = min(int(t), len(cs) - 2)
    f = t - i
    a, b = cs[i], cs[i + 1]
    return tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3))


def alpha_profile(thick: int, core: int) -> list[int]:
    """Opacity from the screen edge inwards: a solid core line, then a soft fade."""
    out = []
    for d in range(thick):
        if d < core:
            out.append(245)
        else:
            x = (d - core) / max(1, thick - core)
            out.append(int(150 * (1 - x) ** 2.2))
    return out


def strip_images(width: int, height: int, thick: int, core: int, colours: tuple[str, ...]):
    """-> {"top","bottom","left","right": PIL RGBA image}; colours run clockwise round the screen so the
    corners meet. Each image has the full-opacity side on the screen edge."""
    from PIL import Image
    per = 2 * (width + height)
    prof = alpha_profile(thick, core)

    def line(n: int, start: float, reverse: bool) -> Image.Image:
        px = [colour_at(colours, (start + (n - 1 - i if reverse else i)) / per) for i in range(n)]
        im = Image.new("RGB", (n, 1))
        im.putdata(px)
        return im

    def strip(n: int, start: float, reverse: bool, inward_down: bool) -> Image.Image:
        rgb = line(n, start, reverse).resize((n, thick), Image.NEAREST)
        col = Image.new("L", (1, thick))
        col.putdata(prof if inward_down else prof[::-1])
        a = col.resize((n, thick), Image.NEAREST)
        rgb.putalpha(a)
        return rgb

    top = strip(width, 0, False, True)
    right = strip(height, width, False, True).rotate(-90, expand=True)  # edge on the right side
    bottom = strip(width, width + height, True, False)
    left = strip(height, 2 * width + height, False, True).rotate(90, expand=True)  # runs bottom -> top
    return {"top": top, "right": right, "bottom": bottom, "left": left}


def bgra_premultiplied(img) -> bytes:
    """PIL RGBA -> bytes in the BGRA, premultiplied order UpdateLayeredWindow wants."""
    from PIL import Image
    pm = img.convert("RGBa")
    r, g, b, a = pm.split()
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


def pulse(t: float, period: float = 2.4, low: int = 150, high: int = 255) -> int:
    """Breathing opacity for time t (seconds)."""
    x = (1 - math.cos(2 * math.pi * (t % period) / period)) / 2
    return int(low + (high - low) * x)


class EdgeGlow:  # pragma: no cover - Windows + wx
    """Create and use on the GUI thread only. set(state) with "off", "active", "listening" or "waiting"."""

    def __init__(self, enabled=lambda: True, capture_ok: bool = False, thick_dip: int = 16):
        import wx
        self.wx = wx
        self.enabled = enabled
        self.capture_ok = capture_ok  # CI screenshots: let the screen grab see the glow
        self.thick_dip = thick_dip
        self.state = "off"
        self.strips: dict[str, _Strip] = {}
        self.geom = None
        self.t0 = 0.0
        self.timer = wx.Timer()
        self.timer.Bind(wx.EVT_TIMER, lambda e: self._tick())
        self.failed = False

    def set(self, state: str) -> None:
        if state not in PALETTES:
            state = "off"
        if state != "off" and (not self.enabled() or self.failed or sys.platform != "win32"):
            state = "off"
        if state == self.state and (state == "off" or self.strips):
            return
        self.state = state
        if state == "off":
            self.timer.Stop()
            for s in self.strips.values():
                s.hide()
            return
        try:
            self._build(state)
        except Exception:  # noqa: BLE001 - the glow is decoration; never break Friday over it
            self.failed = True
            self.state = "off"
            return
        import time
        self.t0 = time.monotonic()
        self._tick()
        self.timer.Start(80)

    def _build(self, state: str) -> None:
        wx = self.wx
        g = wx.Display(0).GetGeometry()
        tmp = wx.Frame(None)
        thick, core = tmp.FromDIP(self.thick_dip), max(2, tmp.FromDIP(3))
        tmp.Destroy()
        imgs = strip_images(g.width, g.height, thick, core, PALETTES[state])
        pos = {"top": (g.x, g.y), "bottom": (g.x, g.y + g.height - thick),
               "left": (g.x, g.y), "right": (g.x + g.width - thick, g.y)}
        for k, im in imgs.items():
            s = self.strips.get(k) or _Strip(self.capture_ok)
            self.strips[k] = s
            s.set_image(im, pos[k])

    def _tick(self) -> None:
        import time
        a = pulse(time.monotonic() - self.t0, 1.6 if self.state == "waiting" else 2.6)
        for s in self.strips.values():
            s.show(a)

    def destroy(self) -> None:
        self.timer.Stop()
        for s in self.strips.values():
            s.destroy()
        self.strips = {}


class _Strip:  # pragma: no cover - Windows
    """One layered, click-through, no-activate, topmost window showing a premultiplied BGRA image."""

    def __init__(self, capture_ok: bool):
        import ctypes
        from ctypes import wintypes
        import wx
        self.ct, self.wt = ctypes, wintypes
        self.frame = wx.Frame(None, title="Friday glow", size=(10, 10),
                              style=wx.FRAME_NO_TASKBAR | wx.STAY_ON_TOP | wx.BORDER_NONE | wx.FRAME_TOOL_WINDOW)
        self.hwnd = self.frame.GetHandle()
        u = self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        g = self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        # 64-bit handles: every GDI call needs pointer-sized argument types
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteObject.restype = wintypes.BOOL
        g.DeleteDC.argtypes = [wintypes.HDC]
        g.DeleteDC.restype = wintypes.BOOL
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.SelectObject.restype = wintypes.HGDIOBJ
        u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        ex = u.GetWindowLongW(self.hwnd, -20)
        # LAYERED | TRANSPARENT (clicks go through) | NOACTIVATE | TOOLWINDOW | TOPMOST
        u.SetWindowLongW(self.hwnd, -20, ex | 0x00080000 | 0x00000020 | 0x08000000 | 0x00000080 | 0x00000008)
        if not capture_ok:
            from . import winapi as W
            W.exclude_from_capture(self.hwnd)
        self.memdc = None
        self.bmp = None
        self.old = None
        self.size = (0, 0)
        self.pos = (0, 0)
        self.shown = False

    def set_image(self, img, pos) -> None:
        ct, wt = self.ct, self.wt
        g = self.gdi32
        self._free()
        w, h = img.size
        data = bgra_premultiplied(img)

        class BITMAPINFOHEADER(ct.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", ct.c_long), ("biHeight", ct.c_long), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", ct.c_long), ("biYPelsPerMeter", ct.c_long), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]
        bih = BITMAPINFOHEADER()
        bih.biSize, bih.biWidth, bih.biHeight = ct.sizeof(BITMAPINFOHEADER), w, -h  # top-down
        bih.biPlanes, bih.biBitCount, bih.biCompression = 1, 32, 0
        g.CreateCompatibleDC.restype = wt.HDC
        g.CreateCompatibleDC.argtypes = [wt.HDC]
        g.CreateDIBSection.restype = wt.HBITMAP
        g.CreateDIBSection.argtypes = [wt.HDC, ct.c_void_p, wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD]
        g.SelectObject.restype = wt.HGDIOBJ
        g.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
        bits = ct.c_void_p()
        self.memdc = g.CreateCompatibleDC(None)
        self.bmp = g.CreateDIBSection(self.memdc, ct.byref(bih), 0, ct.byref(bits), None, 0)
        if not self.bmp or not bits:
            raise OSError("CreateDIBSection failed")
        ct.memmove(bits, data, len(data))
        self.old = g.SelectObject(self.memdc, self.bmp)
        self.size, self.pos = (w, h), pos

    def show(self, alpha: int) -> None:
        ct, wt = self.ct, self.wt

        class BLENDFUNCTION(ct.Structure):
            _fields_ = [("BlendOp", ct.c_ubyte), ("BlendFlags", ct.c_ubyte), ("SourceConstantAlpha", ct.c_ubyte),
                        ("AlphaFormat", ct.c_ubyte)]
        u = self.user32
        u.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ct.POINTER(wt.POINT), ct.POINTER(wt.SIZE), wt.HDC,
                                          ct.POINTER(wt.POINT), wt.COLORREF, ct.POINTER(BLENDFUNCTION), wt.DWORD]
        u.UpdateLayeredWindow.restype = wt.BOOL
        bf = BLENDFUNCTION(0, 0, max(0, min(255, alpha)), 1)  # AC_SRC_OVER, AC_SRC_ALPHA
        dst, size, src = wt.POINT(*self.pos), wt.SIZE(*self.size), wt.POINT(0, 0)
        u.UpdateLayeredWindow(self.hwnd, None, ct.byref(dst), ct.byref(size), self.memdc, ct.byref(src), 0,
                              ct.byref(bf), 2)  # ULW_ALPHA
        if not self.shown:
            u.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
            u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT]
            u.SetWindowPos(self.hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # TOPMOST, no size/move/activate
            self.shown = True

    def hide(self) -> None:
        if self.shown:
            self.user32.ShowWindow(self.hwnd, 0)
            self.shown = False

    def _free(self) -> None:
        g = self.gdi32
        if self.memdc:
            if self.old:
                g.SelectObject(self.memdc, self.old)
            if self.bmp:
                g.DeleteObject(self.bmp)
            g.DeleteDC(self.memdc)
        self.memdc = self.bmp = self.old = None

    def destroy(self) -> None:
        self.hide()
        self._free()
        try:
            self.frame.Destroy()
        except Exception:  # noqa: BLE001
            pass
