"""Glass look for Friday's windows (Windows only, plain ctypes; every call is safe to fail).

How it works: the WebView inside has a transparent background and a blur is put behind the window
(SetWindowCompositionAttribute accent "blur behind", Windows 10 1803+ and 11). Tested on Windows CI:
DWM's own alpha mode (DwmEnableBlurBehindWindow) hides WebView2's content, so it is not used.
When Windows' own "Transparency effects" is off, on battery (if the user wants), or when the user
picks "Fast (solid)", nothing is made transparent and the page uses solid colours."""
from __future__ import annotations

import os
import sys

IS_WIN = sys.platform == "win32"


def windows_build() -> int:
    try:
        return int(sys.getwindowsversion().build) if IS_WIN else 0
    except Exception:  # noqa: BLE001
        return 0


def transparency_enabled() -> bool:
    """Windows Settings > Personalization > Colors > Transparency effects."""
    if not IS_WIN:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return int(winreg.QueryValueEx(k, "EnableTransparency")[0]) != 0
    except OSError:
        return True  # the default on Windows 10 and 11


def on_battery() -> bool:
    if not IS_WIN:
        return False
    import ctypes

    class SPS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    s = SPS()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return False
    except Exception:  # noqa: BLE001
        return False
    return s.ACLineStatus == 0


def battery_saver() -> bool:
    """Windows' battery saver turns blur off; the window must not turn black then (0.7.2)."""
    if not IS_WIN:
        return False
    import ctypes

    class SPS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    s = SPS()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return False
    except Exception:  # noqa: BLE001
        return False
    return s.SystemStatusFlag == 1


# Tint under the blur (AABBGGRR). If Windows can't blur (battery saver, an old GPU driver), this
# colour shows instead, a see-through grey, never the black the 0.7.0 window showed.
TINT_DARK = 0x99302622
TINT_LIGHT = 0x99F5F1EE


def want_glass(style: str, fast_on_battery: bool, transparency: bool | None = None,
               battery: bool | None = None, saver: bool | None = None, safe_drawing: bool = False) -> bool:
    """True when the see-through look should be used (pure logic, tested)."""
    if style != "glass" or safe_drawing:
        return False
    if not (transparency_enabled() if transparency is None else transparency):
        return False
    if battery_saver() if saver is None else saver:
        return False
    if fast_on_battery and (on_battery() if battery is None else battery):
        return False
    return True


def enable_alpha(hwnd: int) -> bool:
    """Lets DWM use per-pixel alpha, so the transparent parts of the page show what is behind."""
    if not IS_WIN:
        return False
    import ctypes
    from ctypes import wintypes

    class BB(ctypes.Structure):
        _fields_ = [("dwFlags", wintypes.DWORD), ("fEnable", wintypes.BOOL), ("hRgnBlur", wintypes.HANDLE),
                    ("fTransitionOnMaximized", wintypes.BOOL)]
    try:
        gdi = ctypes.windll.gdi32
        gdi.CreateRectRgn.restype = wintypes.HANDLE
        rgn = gdi.CreateRectRgn(0, 0, -1, -1)
        bb = BB(0x1 | 0x2, True, rgn, False)  # DWM_BB_ENABLE | DWM_BB_BLURREGION
        hr = ctypes.windll.dwmapi.DwmEnableBlurBehindWindow(wintypes.HWND(hwnd), ctypes.byref(bb))
        gdi.DeleteObject(wintypes.HANDLE(rgn))
        return hr == 0
    except Exception:  # noqa: BLE001
        return False


def set_blur(hwnd: int, on: bool, clear: bool = False, tint: int = TINT_DARK) -> bool:
    """Blur of what is behind the window. ACCENT_ENABLE_BLURBEHIND (3): cheap, works on 10 and 11.
    clear=True: see-through without blur (ACCENT_ENABLE_TRANSPARENTGRADIENT), used for CI pictures."""
    if not IS_WIN:
        return False
    import ctypes
    from ctypes import wintypes

    class ACCENT(ctypes.Structure):
        _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int),
                    ("GradientColor", ctypes.c_uint), ("AnimationId", ctypes.c_int)]

    class WCAD(ctypes.Structure):
        _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]
    try:
        a = ACCENT((2 if clear else 3) if on else 0, 2, 0 if clear else tint, 0)
        d = WCAD(19, ctypes.cast(ctypes.pointer(a), ctypes.c_void_p), ctypes.sizeof(a))  # WCA_ACCENT_POLICY
        return bool(ctypes.windll.user32.SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(d)))
    except Exception:  # noqa: BLE001
        return False


def round_corners(hwnd: int, width: int, height: int, radius: int) -> bool:
    """Clips the window to a rounded rectangle (the blur and the solid look both get round corners)."""
    if not IS_WIN or width <= 0 or height <= 0:
        return False
    import ctypes
    from ctypes import wintypes
    try:
        gdi = ctypes.windll.gdi32
        gdi.CreateRoundRectRgn.restype = wintypes.HANDLE
        rgn = gdi.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius * 2, radius * 2)
        return bool(ctypes.windll.user32.SetWindowRgn(wintypes.HWND(hwnd), wintypes.HANDLE(rgn), True))
    except Exception:  # noqa: BLE001
        return False


def drag(hwnd: int) -> None:
    """Starts moving a frameless window, as if its title bar was pressed."""
    if not IS_WIN:
        return
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.ReleaseCapture()
    u.SendMessageW(wintypes.HWND(hwnd), 0x00A1, 2, 0)  # WM_NCLBUTTONDOWN, HTCAPTION


def apply(hwnd: int, glass: bool, size: tuple[int, int], radius: int, dark: bool = True) -> dict:
    """Sets up one window. Returns what worked (for the log and the CI screenshots)."""
    out = {"glass": False, "blur": False, "round": round_corners(hwnd, size[0], size[1], radius)}
    out["blur"] = set_blur(hwnd, glass, clear=os.environ.get("ROVY_NO_BLUR") == "1",
                           tint=TINT_DARK if dark else TINT_LIGHT)
    out["glass"] = glass and out["blur"]
    return out
