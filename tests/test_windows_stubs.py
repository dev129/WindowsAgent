"""Smoke tests for the Windows-only layer, run anywhere by stubbing the Win32 DLLs.
They check our own logic (key parsing, Unicode typing, UIA element conversion), not Windows itself."""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class _Fn:
    def __init__(self, name, log):
        self.name, self.log = name, log
        self.restype = None
        self.argtypes = None

    def __call__(self, *a):
        self.log.append((self.name, a))
        if self.name == "SendInput":
            return a[0]
        return 0


class _Dll:
    def __init__(self, log):
        self._log = log

    def __getattr__(self, name):
        f = _Fn(name, self._log)
        setattr(self, name, f)
        return f


CALLS: list = []
if not hasattr(ctypes, "WinDLL"):
    ctypes.WinDLL = lambda name, **kw: _Dll(CALLS)  # type: ignore[attr-defined]
    ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE  # type: ignore[attr-defined]
    ctypes.windll = SimpleNamespace(user32=_Dll(CALLS), shcore=_Dll(CALLS))  # type: ignore[attr-defined]
    ctypes.oledll = SimpleNamespace(ole32=_Dll(CALLS))  # type: ignore[attr-defined]

from windowsagent import winapi as W  # noqa: E402
from windowsagent import uia  # noqa: E402


def test_parse_keys():
    assert W.parse_keys("ctrl+l") == [0x11, 0x4C]
    assert W.parse_keys("Alt + F4") == [0x12, 0x73]
    assert W.parse_keys("win+h") == [0x5B, 0x48]
    assert W.parse_keys("pagedown") == [0x22]
    assert W.parse_keys("ctrl+banana") is None


def test_type_unicode_sends_hindi_and_newline_as_shift_enter(monkeypatch):
    # Always record instead of sending, so on real Windows nothing is typed into the desktop.
    monkeypatch.setattr(W, "user32", _Dll(CALLS))
    CALLS.clear()
    assert W.type_unicode("नमस्ते\nok")
    sends = [c for c in CALLS if c[0] == "SendInput"]
    # 6 Devanagari code units + "ok" = 8 unicode events, plus shift+enter (4 key events)
    assert len(sends) == 8 + 4


class FakeEl:
    def __init__(self, props, rect):
        self.p = props
        self.CachedBoundingRectangle = SimpleNamespace(left=rect[0], top=rect[1], right=rect[2], bottom=rect[3])

    def GetCachedPropertyValue(self, pid):
        return self.p.get(pid)


def test_to_element_password_value_never_read():
    d = uia.WindowsDevice.__new__(uia.WindowsDevice)
    pw = FakeEl({uia.P_CTYPE: 50004, uia.P_NAME: "Password", uia.P_PASSWORD: True, uia.P_HAS_VALUE: True,
                 uia.P_VALUE: "hunter2", uia.P_VALUE_RO: False, uia.P_FOCUSABLE: True, uia.P_ENABLED: True},
                (10, 10, 200, 40))
    e = d._to_element(pw, 1, (0, 0, 1000, 800))
    assert e.is_password and e.editable and e.value == ""


def test_to_element_button_and_clip():
    d = uia.WindowsDevice.__new__(uia.WindowsDevice)
    b = FakeEl({uia.P_CTYPE: 50000, uia.P_NAME: "Search", uia.P_HAS_INVOKE: True, uia.P_ENABLED: True},
               (-50, 10, 60, 40))
    e = d._to_element(b, 3, (0, 0, 1000, 800))
    assert e.ctype == "Button" and "invoke" in e.patterns and e.rect == (0, 10, 60, 40)
    off = FakeEl({uia.P_CTYPE: 50000, uia.P_NAME: "x"}, (2000, 10, 2100, 40))
    assert d._to_element(off, 4, (0, 0, 1000, 800)) is None
    pane = FakeEl({uia.P_CTYPE: 50033, uia.P_NAME: ""}, (0, 0, 500, 500))
    assert d._to_element(pane, 5, (0, 0, 1000, 800)) is None


def test_browser_url_from_address_bar():
    from windowsagent.screen import UiElement
    els = [UiElement(1, "Button", "Back"), UiElement(2, "Edit", "Address and search bar", value="youtube.com/watch")]
    assert uia.WindowsDevice._browser_url(els) == "youtube.com/watch"


def test_media_keys_and_own_input_hook(monkeypatch):
    monkeypatch.setattr(W, "user32", _Dll(CALLS))
    assert W.parse_keys("playpause") == [0xB3] and W.parse_keys("nexttrack") == [0xB0]
    seen = []
    monkeypatch.setattr(W, "on_own_input", lambda *xy: seen.append(xy))
    W.press_combo("volumeup")
    W.move(10, 20)
    assert () in seen and (10, 20) in seen


def test_place_window_compensates_invisible_border(monkeypatch):
    # visible frame (DWM) is 7 px inside the outer rect on the left/right/bottom: target must grow by that
    monkeypatch.setattr(W, "user32", _Dll(CALLS))
    monkeypatch.setattr(W, "outer_rect", lambda h: (93, 100, 907, 607))
    monkeypatch.setattr(W, "rect", lambda h: (100, 100, 900, 600))
    CALLS.clear()
    W.place_window(5, 0, 0, 960, 1040)
    pos = [c for c in CALLS if c[0] == "SetWindowPos"][-1][1]
    assert pos[2:6] == (-7, 0, 974, 1047)
