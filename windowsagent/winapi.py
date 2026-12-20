"""Thin ctypes layer over user32 / kernel32 / dwmapi: windows, processes, mouse and keyboard.
Windows only. Kept free of COM so it can be used from any thread."""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:  # pragma: no cover
    dwmapi = None

ULONG_PTR = ctypes.c_size_t
HWND = wintypes.HWND

# ---------------------------------------------------------------- prototypes

def _proto(fn, res, *args):
    fn.restype = res
    fn.argtypes = list(args)
    return fn

_proto(user32.GetForegroundWindow, HWND)
_proto(user32.SetForegroundWindow, wintypes.BOOL, HWND)
_proto(user32.BringWindowToTop, wintypes.BOOL, HWND)
_proto(user32.ShowWindow, wintypes.BOOL, HWND, ctypes.c_int)
_proto(user32.IsIconic, wintypes.BOOL, HWND)
_proto(user32.IsWindow, wintypes.BOOL, HWND)
_proto(user32.IsWindowVisible, wintypes.BOOL, HWND)
_proto(user32.GetWindowTextLengthW, ctypes.c_int, HWND)
_proto(user32.GetWindowTextW, ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int)
_proto(user32.GetClassNameW, ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int)
_proto(user32.GetWindowRect, wintypes.BOOL, HWND, ctypes.POINTER(wintypes.RECT))
_proto(user32.GetWindowThreadProcessId, wintypes.DWORD, HWND, ctypes.POINTER(wintypes.DWORD))
_proto(user32.GetAncestor, HWND, HWND, ctypes.c_uint)
_proto(user32.GetWindow, HWND, HWND, ctypes.c_uint)
_proto(user32.WindowFromPoint, HWND, wintypes.POINT)
_proto(user32.GetCursorPos, wintypes.BOOL, ctypes.POINTER(wintypes.POINT))
_proto(user32.SetCursorPos, wintypes.BOOL, ctypes.c_int, ctypes.c_int)
_proto(user32.GetWindowLongW, ctypes.c_long, HWND, ctypes.c_int)
_proto(user32.SetWindowDisplayAffinity, wintypes.BOOL, HWND, wintypes.DWORD)
_proto(user32.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
_proto(user32.AttachThreadInput, wintypes.BOOL, wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
_proto(kernel32.GetCurrentThreadId, wintypes.DWORD)
_proto(kernel32.OpenProcess, wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_proto(kernel32.CloseHandle, wintypes.BOOL, wintypes.HANDLE)
_proto(kernel32.QueryFullProcessImageNameW, wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD,
       wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)
_proto(user32.EnumWindows, wintypes.BOOL, WNDENUMPROC, wintypes.LPARAM)

GA_ROOT, GA_ROOTOWNER = 2, 3
GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
SW_RESTORE = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WDA_EXCLUDEFROMCAPTURE = 0x11
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14

OWN_PID = os.getpid()


def set_dpi_aware() -> None:
    """Physical pixels everywhere (UIA rectangles, cursor, screenshots must agree)."""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


# ---------------------------------------------------------------- windows & processes

def hwnd_int(h) -> int:
    return int(h or 0)


def foreground() -> int:
    return hwnd_int(user32.GetForegroundWindow())


def root(hwnd: int) -> int:
    return hwnd_int(user32.GetAncestor(hwnd, GA_ROOT)) or hwnd


def title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    if dwmapi is not None:
        try:
            if dwmapi.DwmGetWindowAttribute(HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                            ctypes.byref(r), ctypes.sizeof(r)) == 0:
                return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def pid_of(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def thread_of(hwnd: int) -> int:
    return user32.GetWindowThreadProcessId(hwnd, None)


def process_path(pid: int) -> str:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


def process_name(pid: int) -> str:
    return os.path.basename(process_path(pid)).lower()


def is_own(hwnd: int) -> bool:
    return pid_of(hwnd) == OWN_PID


def is_cloaked(hwnd: int) -> bool:
    if dwmapi is None:
        return False
    v = ctypes.c_int(0)
    try:
        dwmapi.DwmGetWindowAttribute(HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:
        return False
    return v.value != 0


def is_app_window(hwnd: int) -> bool:
    """A window you'd see in Alt+Tab: visible, titled, not a tool window, not cloaked."""
    if not user32.IsWindowVisible(hwnd) or is_cloaked(hwnd):
        return False
    if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
        return False
    if hwnd_int(user32.GetWindow(hwnd, GW_OWNER)):
        return False
    if not title(hwnd).strip():
        return False
    if user32.IsIconic(hwnd):
        return True  # minimized: still an app window (its rect is a tiny off-screen box)
    l, t, r, b = rect(hwnd)
    return r - l > 40 and b - t > 30


def app_windows() -> list[int]:
    """Top-level app windows in Z order (front first)."""
    out: list[int] = []

    def cb(h, _):
        hv = hwnd_int(h)
        if is_app_window(hv):
            out.append(hv)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


VK_F24 = 0x87


def force_foreground(hwnd: int) -> bool:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    fg = foreground()
    if fg and root(fg) == root(hwnd):
        return True
    cur = kernel32.GetCurrentThreadId()
    fg_thread = thread_of(fg) if fg else 0
    attached = False
    if fg_thread and fg_thread != cur:
        attached = bool(user32.AttachThreadInput(cur, fg_thread, True))
    try:
        user32.BringWindowToTop(hwnd)
        ok = bool(user32.SetForegroundWindow(hwnd))
        if not ok:
            # Tapping an unused key (F24) gives this process the last input, which lifts Windows'
            # focus lock. An Alt tap would do the same but puts apps like Notepad in menu mode.
            key_vk(VK_F24, True)
            key_vk(VK_F24, False)
            ok = bool(user32.SetForegroundWindow(hwnd))
    finally:
        if attached:
            user32.AttachThreadInput(cur, fg_thread, False)
    time.sleep(0.15)
    return ok or root(foreground()) == root(hwnd)


def window_at(x: int, y: int) -> int:
    return root(hwnd_int(user32.WindowFromPoint(wintypes.POINT(x, y))))


def cursor() -> tuple[int, int]:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def exclude_from_capture(hwnd: int) -> bool:
    """Keeps WindowsAgent's own windows out of screenshots (Windows 10 2004+)."""
    try:
        return bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False


def virtual_screen() -> tuple[int, int, int, int]:
    x, y = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    w, h = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    return x, y, x + w, y + h


# ---------------------------------------------------------------- SendInput

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


_proto(user32.SendInput, wintypes.UINT, wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x2, 0x4
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x8, 0x10
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x800, 0x1000
WHEEL_DELTA = 120


def _send(*inputs: INPUT) -> bool:
    arr = (INPUT * len(inputs))(*inputs)
    return user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) == len(inputs)


def _mouse(flags: int, data: int = 0) -> INPUT:
    i = INPUT(type=INPUT_MOUSE)
    i.u.mi = MOUSEINPUT(0, 0, ctypes.c_uint32(data).value, flags, 0, 0)
    return i


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


# Called with (x, y) for our own mouse moves and () for our own key presses, so the
# InterruptWatcher can tell the agent's input from yours.
on_own_input = None


def _own(*xy) -> None:
    if on_own_input is not None:
        try:
            on_own_input(*xy)
        except Exception:
            pass


def move(x: int, y: int) -> None:
    _own(int(x), int(y))
    user32.SetCursorPos(int(x), int(y))
    _own(int(x), int(y))


def click(x: int, y: int, button: str = "left", double: bool = False) -> bool:
    move(x, y)
    time.sleep(0.05)
    down, up = ((MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP) if button == "right"
                else (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP))
    ok = _send(_mouse(down), _mouse(up))
    if double:
        time.sleep(0.06)
        ok = _send(_mouse(down), _mouse(up)) and ok
    return ok


def wheel(x: int, y: int, direction: str, notches: int) -> bool:
    move(x, y)
    time.sleep(0.03)
    ok = True
    for _ in range(max(1, notches)):
        if direction in ("up", "down"):
            ok = _send(_mouse(MOUSEEVENTF_WHEEL, WHEEL_DELTA if direction == "up" else -WHEEL_DELTA)) and ok
        else:
            ok = _send(_mouse(MOUSEEVENTF_HWHEEL, WHEEL_DELTA if direction == "right" else -WHEEL_DELTA)) and ok
        time.sleep(0.03)
    return ok


VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "control": 0x11, "alt": 0x12, "pause": 0x13, "capslock": 0x14, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22, "end": 0x23,
    "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C,
    "insert": 0x2D, "ins": 0x2D, "delete": 0x2E, "del": 0x2E, "win": 0x5B, "windows": 0x5B,
    "lwin": 0x5B, "apps": 0x5D, "menu": 0x5D,
    ";": 0xBA, "=": 0xBB, "plus": 0xBB, ",": 0xBC, "comma": 0xBC, "-": 0xBD, "minus": 0xBD,
    ".": 0xBE, "period": 0xBE, "/": 0xBF, "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF,
    "nexttrack": 0xB0, "prevtrack": 0xB1, "stopmedia": 0xB2, "playpause": 0xB3,
}
for _i in range(26):
    VK[chr(ord("a") + _i)] = 0x41 + _i
for _i in range(10):
    VK[str(_i)] = 0x30 + _i
for _i in range(1, 25):
    VK[f"f{_i}"] = 0x6F + _i
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D}


def key_vk(vk: int, down: bool) -> bool:
    _own()
    flags = (0 if down else KEYEVENTF_KEYUP) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)
    return _send(_key(vk=vk, flags=flags))


def parse_keys(keys: str) -> list[int] | None:
    parts = [p for p in keys.lower().replace(" ", "").split("+") if p]
    if not parts and "+" in keys:
        parts = ["plus"]
    vks = []
    for p in parts:
        if p not in VK:
            return None
        vks.append(VK[p])
    return vks or None


def press_combo(keys: str) -> bool:
    vks = parse_keys(keys)
    if not vks:
        return False
    for vk in vks:
        key_vk(vk, True)
        time.sleep(0.02)
    for vk in reversed(vks):
        key_vk(vk, False)
        time.sleep(0.02)
    return True


def type_unicode(text: str) -> bool:
    """Types any text (Hindi included) as Unicode key events. '\\n' becomes Shift+Enter so a chat
    box never sends a message mid-text; Enter is a separate, gated action."""
    ok = True
    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            ok = press_combo("shift+enter") and ok
            continue
        _own()
        data = ch.encode("utf-16-le")
        for k in range(0, len(data), 2):
            unit = int.from_bytes(data[k:k + 2], "little")
            ok = _send(_key(scan=unit, flags=KEYEVENTF_UNICODE),
                       _key(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)) and ok
        time.sleep(0.004)
    return ok


# ---------------------------------------------------------------- layouts, lock, esc state (0.3.0)

class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


_proto(user32.MonitorFromWindow, wintypes.HANDLE, HWND, wintypes.DWORD)
_proto(user32.GetMonitorInfoW, wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(MONITORINFO))
_proto(user32.SetWindowPos, wintypes.BOOL, HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
       ctypes.c_uint)
_proto(user32.IsZoomed, wintypes.BOOL, HWND)
_proto(user32.LockWorkStation, wintypes.BOOL)
_proto(user32.GetAsyncKeyState, ctypes.c_short, ctypes.c_int)

MONITOR_DEFAULTTONEAREST = 2
SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0004, 0x0010, 0x0020
SW_MAXIMIZE = 3
VK_ESCAPE = 0x1B


def work_area(hwnd: int) -> tuple[int, int, int, int]:
    """The monitor's area without the taskbar, for the monitor the window is on."""
    mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if mon and user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        r = mi.rcWork
        return r.left, r.top, r.right, r.bottom
    return virtual_screen()


def monitor_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """The whole monitor (taskbar included) the window is on."""
    mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if mon and user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        r = mi.rcMonitor
        return r.left, r.top, r.right, r.bottom
    return None


def fullscreen_foreground() -> bool:
    """0.9: an app (an exam page, a video, a game) covers the whole monitor, taskbar included."""
    try:
        h = foreground()
        if not h or is_own(h) or class_name(h) in ("Progman", "WorkerW", "Shell_TrayWnd"):
            return False
        m = monitor_rect(h)
        return bool(m) and outer_rect(h) == m
    except Exception:
        return False


def outer_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def is_maximized(hwnd: int) -> bool:
    return bool(user32.IsZoomed(hwnd))


def place_window(hwnd: int, left: int, top: int, width: int, height: int) -> bool:
    """Moves the window so its *visible* frame fills the rectangle (Windows 10/11 add invisible
    resize borders around the visible frame, which would otherwise leave gaps)."""
    if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.1)
    ol, ot, orr, ob = outer_rect(hwnd)
    vl, vt, vr, vb = rect(hwnd)
    dl, dt_, dr, db = vl - ol, vt - ot, orr - vr, ob - vb
    return bool(user32.SetWindowPos(hwnd, None, left - dl, top - dt_, width + dl + dr, height + dt_ + db,
                                    SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED))


def maximize_window(hwnd: int) -> bool:
    return bool(user32.ShowWindow(hwnd, SW_MAXIMIZE)) or is_maximized(hwnd)


def lock_pc() -> bool:
    return bool(user32.LockWorkStation())


def esc_down() -> bool:
    return bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", wintypes.DWORD),
                ("BatteryFullLifeTime", wintypes.DWORD)]


def battery() -> tuple[int, bool] | None:
    st = SYSTEM_POWER_STATUS()
    if not kernel32.GetSystemPowerStatus(ctypes.byref(st)) or st.BatteryFlag == 128 or st.BatteryLifePercent > 100:
        return None
    return int(st.BatteryLifePercent), st.ACLineStatus == 1


# ---------------------------------------------------------------- monitors, minimize/restore/close (0.4.0)

MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                     wintypes.LPARAM)
_proto(user32.EnumDisplayMonitors, wintypes.BOOL, wintypes.HDC, ctypes.c_void_p, MONITORENUMPROC, wintypes.LPARAM)
_proto(user32.PostMessageW, wintypes.BOOL, HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM)
SW_MINIMIZE_ = 6
WM_CLOSE = 0x0010


def monitors() -> list[tuple[int, int, int, int]]:
    """Work area (without taskbar) of every display, left to right."""
    out: list[tuple[int, int, int, int]] = []

    def cb(hmon, _hdc, _rc, _lp):
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            out.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    return sorted(out) or [virtual_screen()]


def minimize_window(hwnd: int) -> bool:
    user32.ShowWindow(hwnd, SW_MINIMIZE_)
    return bool(user32.IsIconic(hwnd))


def restore_window(hwnd: int) -> bool:
    user32.ShowWindow(hwnd, SW_RESTORE)
    return force_foreground(hwnd)


_proto(user32.SetWindowLongW, ctypes.c_long, HWND, ctypes.c_int, ctypes.c_long)
_proto(user32.SetLayeredWindowAttributes, wintypes.BOOL, HWND, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD)
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_NOACTIVATE = 0x00080000, 0x00000020, 0x08000000
LWA_COLORKEY = 0x1


def make_click_through(hwnd: int, key_rgb: tuple[int, int, int]) -> bool:
    """See-through (pixels of key_rgb are invisible), clicks go to the window below, never takes focus."""
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    r, g, b = key_rgb
    return bool(user32.SetLayeredWindowAttributes(hwnd, r | (g << 8) | (b << 16), 0, LWA_COLORKEY))


def close_window(hwnd: int) -> bool:
    """Asks the window to close, like its X button (the app can still ask to save)."""
    return bool(user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))


class LayoutBackend:
    """layouts.Backend on real windows."""

    def monitors(self):
        return monitors()

    def minimize(self, hwnd: int) -> bool:
        return minimize_window(hwnd)

    def restore(self, hwnd: int) -> bool:
        return restore_window(hwnd)

    def close(self, hwnd: int) -> bool:
        return close_window(hwnd)

    def windows(self) -> list[tuple[int, str, str]]:
        return [(h, title(h), process_name(pid_of(h))) for h in app_windows() if not is_own(h)]

    def work_area(self, hwnd: int):
        return work_area(hwnd)

    def get_rect(self, hwnd: int):
        return rect(hwnd)

    def is_maximized(self, hwnd: int) -> bool:
        return is_maximized(hwnd)

    def place(self, hwnd: int, l: int, t: int, w: int, h: int) -> bool:
        return place_window(hwnd, l, t, w, h)

    def maximize(self, hwnd: int) -> bool:
        return maximize_window(hwnd)
