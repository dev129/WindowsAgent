"""L1/L2 on Windows: reads the target window with UI Automation (no screenshots needed) and
acts on it with real mouse/keyboard input. Implements agent.Device.

Threading: everything here runs on the agent thread, which joins COM's multithreaded
apartment in thread_init(). The GUI thread never imports comtypes."""
from __future__ import annotations

import ctypes
import re
import sys
import threading
import time

from . import actmode
from . import apps as _apps
from . import capture as _capture
from . import safety
from . import winapi as W
from .screen import CONTROL_TYPES, Screen, UiElement, keep_element

MAX_ELEMENTS = 350
COINIT_MULTITHREADED = 0x0

# UI Automation property ids
P_RECT, P_PID, P_CTYPE, P_NAME = 30001, 30002, 30003, 30005
P_FOCUSED, P_FOCUSABLE, P_ENABLED, P_AUTOID, P_CLASS, P_HELP = 30008, 30009, 30010, 30011, 30012, 30013
P_PASSWORD, P_OFFSCREEN = 30019, 30022
P_HAS_EXPAND, P_HAS_INVOKE, P_HAS_SCROLL = 30028, 30031, 30034
P_HAS_SELITEM, P_HAS_TOGGLE, P_HAS_VALUE = 30036, 30041, 30043
P_VALUE, P_VALUE_RO, P_EXPAND_STATE, P_SELECTED, P_TOGGLE = 30045, 30046, 30070, 30079, 30086
CACHE_PROPS = [P_RECT, P_CTYPE, P_NAME, P_FOCUSED, P_FOCUSABLE, P_ENABLED, P_AUTOID, P_CLASS, P_HELP,
               P_PASSWORD, P_HAS_EXPAND, P_HAS_INVOKE, P_HAS_SCROLL, P_HAS_SELITEM, P_HAS_TOGGLE,
               P_HAS_VALUE, P_VALUE, P_VALUE_RO, P_EXPAND_STATE, P_SELECTED, P_TOGGLE]
PAT_INVOKE, PAT_VALUE, PAT_EXPAND, PAT_SELITEM, PAT_TOGGLE = 10000, 10002, 10005, 10010, 10015
TREE_DESCENDANTS = 4

BROWSERS = {"chrome.exe": "Google Chrome", "msedge.exe": "Microsoft Edge", "firefox.exe": "Firefox",
            "brave.exe": "Brave", "opera.exe": "Opera", "vivaldi.exe": "Vivaldi", "arc.exe": "Arc"}
FRIENDLY = {"explorer.exe": "File Explorer", "winword.exe": "Word", "excel.exe": "Excel",
            "powerpnt.exe": "PowerPoint", "notepad.exe": "Notepad", "code.exe": "VS Code",
            "whatsapp.exe": "WhatsApp", "spotify.exe": "Spotify", "ms-teams.exe": "Teams",
            "applicationframehost.exe": "Windows app", "windowsterminal.exe": "Terminal"}
ADDRESS_BAR = re.compile(r"address|search bar|url|location|search or enter", re.I)
DESKTOP_CLASSES = {"Progman", "WorkerW"}


def _co_init() -> None:
    try:
        ctypes.oledll.ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    except OSError:
        pass  # already initialised on this thread


def _call_with_timeout(fn, timeout: float = 4.0) -> bool:
    """Runs a UIA pattern call (Invoke etc. can block while an app shows a dialog)."""
    box = {"ok": False}

    def run():
        _co_init()
        try:
            fn()
            box["ok"] = True
        except Exception:
            box["ok"] = False

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    return box["ok"] or t.is_alive()  # still running = the call went through and the app is busy


def _keep_mta() -> None:
    """0.10: one thread that never leaves COM's multithreaded apartment, so the UI Automation objects
    made once stay valid for every task thread (each joins the same apartment)."""
    _co_init()
    threading.Event().wait()


class WindowsDevice:
    def __init__(self) -> None:
        self.uia = None
        self.UIA = None
        self.apps = _apps.AppIndex()
        self.target: int = 0  # hwnd the agent is working in
        self.last_external: int = 0  # last foreground window that isn't ours (GUI timer updates it)
        self.before_input = lambda x, y: None  # GUI moves its status pill out of the way
        # 0.10 background mode (Freefall idea): act through UI Automation, the pointer stays put
        self.mode = "drive"
        self.retry = False  # the agent sets it when the same action repeats on an unchanged window
        self.last_how = ""  # "pattern" / "value" / "mouse" / "keys", for the timing log
        self.used_prefetch = False
        self._pre = None  # (taken_at, hwnd, title, rect, screen) read when the bar opened
        self._snap_lock = threading.Lock()
        self._init_lock = threading.Lock()
        threading.Thread(target=self.apps.refresh, daemon=True).start()
        threading.Thread(target=_keep_mta, name="uia-mta", daemon=True).start()

    # ------------------------------------------------------------------ setup

    def thread_init(self) -> None:
        _co_init()
        with self._init_lock:
            if self.uia is not None:  # 0.10: set up once; the objects live in the process's MTA
                return
            self._setup()

    def _setup(self) -> None:
        sys.coinit_flags = COINIT_MULTITHREADED  # read by comtypes on first import
        import comtypes  # noqa: F401
        import comtypes.client as cc
        cc.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as UIA
        self.UIA = UIA
        self.uia = cc.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
        self._cache = self.uia.CreateCacheRequest()
        for pid in CACHE_PROPS:
            self._cache.AddProperty(pid)
        self._cond = self.uia.CreateAndCondition(
            self.uia.ControlViewCondition,
            self.uia.CreatePropertyCondition(P_OFFSCREEN, False))

    def note_foreground(self, hwnd: int) -> None:
        hwnd = W.root(hwnd)
        if hwnd and not W.is_own(hwnd):
            self.last_external = hwnd

    # ------------------------------------------------------------------ target window

    def _pick_target(self) -> int:
        fg = W.root(W.foreground())
        if fg and not W.is_own(fg):
            return fg
        for cand in (self.target, self.last_external):
            if cand and W.user32.IsWindow(cand) and W.user32.IsWindowVisible(cand) and not W.is_own(cand):
                return cand
        for h in W.app_windows():
            if not W.is_own(h):
                return h
        return W.hwnd_int(W.user32.GetShellWindow())

    def _ensure_front(self) -> None:
        if self.target and W.root(W.foreground()) != self.target and W.user32.IsWindow(self.target):
            W.force_foreground(self.target)

    # ------------------------------------------------------------------ reading

    def wait_idle(self) -> None:
        """Short settle: wait until the window title and size stop changing (max ~2s)."""
        h = self._pick_target()
        if self._pre_ok(h):
            return  # 0.10: read moments ago when the bar opened
        last = None
        for _ in range(8):
            cur = (W.title(h), W.rect(h)) if h else None
            if cur == last:
                break
            last = cur
            time.sleep(0.25)

    def snapshot(self) -> Screen | None:
        with self._snap_lock:
            pre, self._pre = self._pre, None
            h = self._pick_target()
            if pre is not None and actmode.prefetch_usable(pre, time.monotonic(), h, W.title(h), W.rect(h)):
                s, self.used_prefetch = pre[4], True
                self.target = h
            else:
                s, self.used_prefetch = self._snapshot(), False
        self._last_screen_elements = s.elements if s else None
        return s

    def _pre_ok(self, h: int) -> bool:
        pre = self._pre
        try:
            return pre is not None and actmode.prefetch_usable(pre, time.monotonic(), h, W.title(h), W.rect(h))
        except Exception:
            return False

    def prefetch(self) -> None:
        """0.10: read the front window now (bar opened / wake word), so the task's first look is instant."""
        def run():
            try:
                self.thread_init()
                if not self._snap_lock.acquire(blocking=False):
                    return  # a task is reading right now
                try:
                    s = self._snapshot()
                    if s is not None and not s.own_app:
                        self._pre = (time.monotonic(), s.hwnd, s.title, s.rect, s)
                finally:
                    self._snap_lock.release()
            except Exception:
                self._pre = None
        threading.Thread(target=run, name="uia-prefetch", daemon=True).start()

    def _snapshot(self) -> Screen | None:
        hwnd = self._pick_target()
        if not hwnd:
            return None
        self.target = hwnd
        pid = W.pid_of(hwnd)
        proc = W.process_name(pid) or "unknown.exe"
        cls = W.class_name(hwnd)
        if cls in DESKTOP_CLASSES:
            label = "Desktop"
        else:
            label = BROWSERS.get(proc) or FRIENDLY.get(proc) or proc.removesuffix(".exe").title()
        screen = Screen(process=proc, app_label=label, title=W.title(hwnd), hwnd=hwnd,
                        rect=W.rect(hwnd), own_app=(pid == W.OWN_PID))
        if screen.own_app:
            return screen.finalize()
        try:
            root = self.uia.ElementFromHandle(hwnd)
            arr = root.FindAllBuildCache(TREE_DESCENDANTS, self._cond, self._cache)
            n = arr.Length if arr else 0
        except Exception:
            return screen.finalize()
        wl, wt, wr, wb = screen.rect
        els: list[UiElement] = []
        skipped = 0
        for i in range(n):
            if len(els) >= MAX_ELEMENTS:
                skipped = n - i  # 0.7.2: big pages (Gmail) have thousands; don't touch the rest
                break
            try:
                e = arr.GetElement(i)
                el = self._to_element(e, len(els) + 1, (wl, wt, wr, wb))
            except Exception:
                continue
            if el is None:
                continue
            els.append(el)
        screen.elements = els
        screen.truncated = skipped
        if proc in BROWSERS:
            screen.url = self._browser_url(els)
        return screen.finalize()

    def _to_element(self, e, eid: int, wrect) -> UiElement | None:
        g = e.GetCachedPropertyValue
        r = e.CachedBoundingRectangle
        l, t, rr, b = max(r.left, wrect[0]), max(r.top, wrect[1]), min(r.right, wrect[2]), min(r.bottom, wrect[3])
        if rr - l < 2 or b - t < 2:
            return None
        ctype = CONTROL_TYPES.get(int(g(P_CTYPE) or 0), "Custom")
        name = (g(P_NAME) or "").strip()
        pats = set()
        if g(P_HAS_INVOKE):
            pats.add("invoke")
        if g(P_HAS_TOGGLE):
            pats.add("toggle")
        if g(P_HAS_SELITEM):
            pats.add("selection_item")
        if g(P_HAS_EXPAND):
            pats.add("expand")
        if g(P_HAS_VALUE):
            pats.add("value")
        if g(P_HAS_SCROLL):
            pats.add("scroll")
        is_pw = bool(g(P_PASSWORD))
        value = ""
        readonly = True
        if "value" in pats:
            readonly = bool(g(P_VALUE_RO))
            if not is_pw:
                value = str(g(P_VALUE) or "")[:400]
        focusable = bool(g(P_FOCUSABLE))
        if not keep_element(ctype, name, value, focusable, frozenset(pats), (l, t, rr, b)):
            return None
        editable = (ctype in ("Edit", "ComboBox", "Document") and "value" in pats and not readonly) or \
                   (ctype == "Edit" and "value" not in pats and focusable)
        checked = None
        if "toggle" in pats:
            ts = g(P_TOGGLE)
            checked = None if ts not in (0, 1) else bool(ts)
        expanded = None
        if "expand" in pats:
            st = g(P_EXPAND_STATE)
            expanded = None if st == 3 or st is None else st in (1, 2)
        return UiElement(
            id=eid, ctype=ctype, name=name, value=value,
            automation_id=str(g(P_AUTOID) or ""), help_text=str(g(P_HELP) or ""),
            rect=(l, t, rr, b), enabled=bool(g(P_ENABLED)), focused=bool(g(P_FOCUSED)),
            focusable=focusable, is_password=is_pw, editable=editable, checked=checked,
            selected=(bool(g(P_SELECTED)) if "selection_item" in pats else None),
            expanded=expanded, patterns=frozenset(pats), ref=e)

    @staticmethod
    def _browser_url(els: list[UiElement]) -> str:
        for el in els:
            if el.ctype in ("Edit", "ComboBox") and (ADDRESS_BAR.search(el.name) or el.automation_id == "urlbar-input"):
                return el.value.strip()
        return ""

    def capture(self, screen: Screen) -> str | None:
        return _capture.capture_window(screen)

    def focused_element(self) -> UiElement | None:
        self._ensure_front()
        try:
            f = self.uia.GetFocusedElementBuildCache(self._cache)
        except Exception:
            return None
        if f is None:
            return None
        try:
            if int(f.CurrentProcessId) == W.OWN_PID:
                return None
            el = self._to_element(f, 0, (-10**6, -10**6, 10**6, 10**6))
        except Exception:
            return None
        if el is None:
            return None
        # When focus is inside an element we already listed, reuse its id.
        for listed in (self._last_screen_elements or []):
            if listed.rect == el.rect and listed.ctype == el.ctype:
                el.id = listed.id
                break
        return el

    _last_screen_elements: list[UiElement] | None = None

    # ------------------------------------------------------------------ apps / windows

    def find_app(self, name: str):
        return self.apps.find(name)

    def launch(self, app) -> bool:
        return self.apps.launch(app)

    def open_url(self, url: str) -> bool:
        return _apps.open_url(url)

    def open_new_window(self, url: str) -> bool:
        return _apps.open_new_window(url)

    def list_windows(self) -> list[tuple[int, str, str]]:
        out = []
        for h in W.app_windows():
            if W.is_own(h):
                continue
            out.append((h, W.title(h), W.process_name(W.pid_of(h))))
        return out

    def switch_window(self, hwnd: int) -> bool:
        ok = W.force_foreground(hwnd)
        if ok:
            self.target = hwnd
        return ok

    # ------------------------------------------------------------------ acting

    def _point_is_target(self, x: int, y: int) -> bool:
        return W.window_at(x, y) == self.target

    def _bg(self) -> bool:
        return actmode.norm_mode(self.mode) == "background"

    def _keep(self):
        return actmode.KeepPointer(self._bg(), W.cursor, W.move)

    def click(self, el: UiElement, button: str, double: bool) -> bool:
        if el.ref is not None and actmode.click_plan(el.patterns, button, double, self.mode, self.retry) == "pattern":
            if self._pattern_click(el):  # 0.10 background: no pointer, no focus change
                self.last_how = "pattern"
                return True
        self._ensure_front()
        x, y = el.center
        self.before_input(x, y)
        if not self._point_is_target(x, y) and el.ref is not None and button == "left" and not double:
            # Something covers it (a popup, our pill): use the element's own action instead.
            if self._pattern_click(el):
                self.last_how = "pattern"
                return True
        self.last_how = "mouse"
        with self._keep():
            return W.click(x, y, button, double)

    def _pattern_click(self, el: UiElement) -> bool:
        UIA, ref = self.UIA, el.ref
        try:
            if "invoke" in el.patterns:
                return _call_with_timeout(lambda: ref.GetCurrentPattern(PAT_INVOKE)
                                          .QueryInterface(UIA.IUIAutomationInvokePattern).Invoke())
            if "toggle" in el.patterns:
                return _call_with_timeout(lambda: ref.GetCurrentPattern(PAT_TOGGLE)
                                          .QueryInterface(UIA.IUIAutomationTogglePattern).Toggle())
            if "selection_item" in el.patterns:
                return _call_with_timeout(lambda: ref.GetCurrentPattern(PAT_SELITEM)
                                          .QueryInterface(UIA.IUIAutomationSelectionItemPattern).Select())
            if "expand" in el.patterns:
                def ec():
                    p = ref.GetCurrentPattern(PAT_EXPAND).QueryInterface(UIA.IUIAutomationExpandCollapsePattern)
                    (p.Collapse if el.expanded else p.Expand)()
                return _call_with_timeout(ec)
        except Exception:
            return False
        return False

    def click_xy(self, x: int, y: int, button: str, double: bool) -> bool:
        self._ensure_front()
        self.before_input(x, y)
        self.last_how = "mouse"
        with self._keep():
            return W.click(x, y, button, double)

    def _set_value(self, el: UiElement, text: str) -> bool:
        """0.10 background typing: ValuePattern.SetValue, then read it back. False = type for real."""
        UIA, ref = self.UIA, el.ref
        try:
            if not _call_with_timeout(lambda: ref.GetCurrentPattern(PAT_VALUE)
                                      .QueryInterface(UIA.IUIAutomationValuePattern).SetValue(text)):
                return False
            got = ref.GetCurrentPattern(PAT_VALUE).QueryInterface(UIA.IUIAutomationValuePattern).CurrentValue
        except Exception:
            return False
        return actmode.value_matches(text, got)

    def type_text(self, el: UiElement | None, text: str, enter: bool) -> bool:
        if el is not None and el.ref is not None:
            secret = el.is_password or el.is_secret or safety.is_secret_field(
                el.is_password, el.editable, " ".join([el.name, el.automation_id, el.help_text]))
            proc = W.process_name(W.pid_of(self.target)) if self.target else ""
            if actmode.type_plan(mode=self.mode, patterns=el.patterns, ctype=el.ctype, editable=el.editable,
                                 secret=secret, process=proc or "", text=text, enter=enter, retry=self.retry) == "value":
                if self._set_value(el, text):
                    self.last_how = "value"
                    return True
        self.last_how = "keys"
        self._ensure_front()
        if el is not None:
            focused = False
            if el.ref is not None:
                try:
                    el.ref.SetFocus()
                    focused = True
                except Exception:
                    focused = False
            if not focused:
                x, y = el.center
                self.before_input(x, y)
                with self._keep():
                    W.click(x, y)
            time.sleep(0.1)
        f = self.focused_element()
        if f is None or not f.editable:
            return False
        if f.is_password or f.is_secret or safety.is_secret_field(
                f.is_password, f.editable, " ".join([f.name, f.automation_id, f.help_text])):
            return False  # never type into a secret field, whatever the model asked
        if f.ctype in ("Edit", "ComboBox"):
            W.press_combo("ctrl+a")  # replace, as the tool says
            time.sleep(0.05)
        ok = W.type_unicode(text)
        if enter:
            time.sleep(0.15)
            ok = W.press_combo("enter") and ok
        return ok

    def press_keys(self, keys: str) -> bool:
        if W.parse_keys(keys) is None:
            return False
        if not keys.lower().startswith("win"):
            self._ensure_front()
        return W.press_combo(keys)

    def scroll(self, x: int, y: int, direction: str, amount: int) -> bool:
        self._ensure_front()
        self.before_input(x, y)
        self.last_how = "mouse"
        with self._keep():
            return W.wheel(x, y, direction, amount)

    def failsafe_triggered(self) -> bool:
        x, y = W.cursor()
        return x <= 1 and y <= 1
