"""Friday's glass windows: wx frames that host one Edge WebView2 page each (web/rovy.html), plus the
tray icon. 0.7.0: no chat panel. The pill at the top center is also the Alt+Space type bar, the main
window is Settings (with History), and Host (hidden) keeps the old ChatFrame methods so the app logic
in gui.AgentApp stays the same for both UIs. If WebView2 is missing, gui.py falls back to the old windows."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import wx
import wx.adv
import wx.html2 as H

from . import APP_NAME, VERSION
from . import gate as G
from . import glass as GL
from . import ui_theme as UT
from . import webui as WU
from . import winapi as W

PAGE = Path(__file__).resolve().parent / "web" / "rovy.html"
ICON = Path(__file__).resolve().parent / "assets" / "icon.ico"
EV_MSG = getattr(H, "EVT_WEBVIEW_SCRIPT_MESSAGE_RECEIVED", None) or wx.PyEventBinder(H.wxEVT_WEBVIEW_SCRIPT_MESSAGE_RECEIVED)
EV_CREATED = getattr(H, "EVT_WEBVIEW_CREATED", None) or wx.PyEventBinder(H.wxEVT_WEBVIEW_CREATED)
ANSWERS = {"allow": G.ALLOW, "deny": G.DENY, "continue": G.CONTINUE, "safe": G.SAFE_OVERRIDE}


def available() -> bool:
    try:
        return bool(H.WebView.IsBackendAvailable(H.WebViewBackendEdge))
    except Exception:  # noqa: BLE001
        return False


class WebFrame(wx.Frame):
    """A frameless window with one transparent WebView. Messages to the page wait until it is ready."""
    RADIUS = 22

    def __init__(self, app, view: str, size: tuple[int, int], title: str, extra_style: int = 0,
                 taskbar: bool = False):
        style = (0 if taskbar else wx.FRAME_NO_TASKBAR) | wx.BORDER_NONE | extra_style
        super().__init__(None, title=title, size=size, style=style)
        self.app, self.view, self.ready, self.queue = app, view, False, []
        if ICON.exists():
            self.SetIcon(wx.Icon(str(ICON), wx.BITMAP_TYPE_ICO))
        self.SetBackgroundColour(wx.BLACK)  # black + DWM alpha = see-through where the page is transparent
        wv = self.wv = H.WebView.New(H.WebViewBackendEdge)
        try:
            if wv.IsTransparentBackgroundSupported():
                wv.SetBackgroundColour(wx.TransparentColour)
        except Exception:  # noqa: BLE001
            pass
        wv.Create(self, size=size)
        s = wx.BoxSizer()
        s.Add(wv, 1, wx.EXPAND)
        self.SetSizer(s)
        wv.Bind(EV_MSG, self._on_msg)
        wv.Bind(EV_CREATED, self._on_created)
        wv.Bind(H.EVT_WEBVIEW_NEWWINDOW, lambda e: e.Veto() if hasattr(e, "Veto") else None)
        wv.Bind(H.EVT_WEBVIEW_NAVIGATING, self._on_nav)
        self.Bind(wx.EVT_SIZE, self._on_size)
        self.Bind(wx.EVT_CLOSE, lambda e: self.Hide() if e.CanVeto() else e.Skip())
        self.glass_info = {}

    # --- page plumbing
    def _on_created(self, _e):
        try:
            self.wv.EnableContextMenu(False)
            self.wv.EnableAccessToDevTools(False)
        except Exception:  # noqa: BLE001
            pass
        self.wv.AddScriptMessageHandler("rovy")
        self.wv.LoadURL(PAGE.as_uri() + "?view=" + self.view)

    def _on_nav(self, e):
        url = e.GetURL()
        if not url.startswith(PAGE.parent.as_uri()) and not url.startswith("about:"):
            e.Veto()  # the page never navigates away; links go through "link" to the real browser

    def _on_msg(self, e):
        try:
            m = json.loads(e.GetString())
        except ValueError:
            return
        if m.get("a") == "pong":
            import time as _t
            self.last_pong = _t.monotonic()
            return
        if m.get("a") == "ready":
            self.ready = True
            self.on_ready()
            for js in self.queue:
                self._run(js)
            self.queue = []
            return
        try:
            self.on_action(m)
        except Exception as ex:  # noqa: BLE001 - a bad click never takes the app down
            self.app.log("error", f"UI: {type(ex).__name__}: {ex}")

    def _run(self, js: str):
        try:
            if hasattr(self.wv, "RunScriptAsync"):
                self.wv.RunScriptAsync(js)
            else:
                self.wv.RunScript(js)
        except Exception:  # noqa: BLE001
            pass

    def post(self, payload: dict):
        js = WU.js_call("rovyRecv", payload)
        if self.ready:
            self._run(js)
        else:
            self.queue.append(js)

    def on_ready(self):
        self.post({"type": "init", "look": self.app.look()})

    def on_action(self, m: dict):
        a = m.get("a")
        if a == "drag":
            GL.drag(self.GetHandle())
        elif a == "link":
            href = str(m.get("href", ""))
            if href.startswith(("https://", "http://")):
                import webbrowser
                webbrowser.open(href)
        elif a == "hide":
            self.Hide()
        elif a == "answer":
            v = m.get("v")
            if v in ANSWERS:
                self.app.answer(ANSWERS[v])
        elif a == "stop":
            self.app.stop("Stopped by you")

    # --- look
    def _on_size(self, e):
        e.Skip()
        wx.CallAfter(self.apply_look)

    def apply_look(self):
        if not self:
            return
        w, h = self.GetSize()
        self.glass_info = GL.apply(self.GetHandle(), self.app.glass_on(), (w, h), self.FromDIP(self.RADIUS),
                                   dark=bool(getattr(self.app, "dark", True)))

    def apply_theme(self):
        self.post({"type": "look", "look": self.app.look()})
        self.apply_look()

    def show_quiet(self):
        """Show without taking the focus (the pill, a reminder)."""
        if not self.IsShown():
            self.ShowWithoutActivating()
            W.exclude_from_capture(self.GetHandle())
            self.apply_look()


class Host(wx.Frame):
    """Never shown. Owns the hotkeys and keeps the old ChatFrame methods (add, set_state, show_wait, ...)
    so AgentApp works the same; messages go to the bar / pill, Settings toasts and History instead."""
    MAX_MESSAGES = 250

    def __init__(self, app):
        super().__init__(None, title=f"{APP_NAME} host", size=(1, 1), style=wx.FRAME_NO_TASKBAR | wx.BORDER_NONE)
        self.app = app
        self.messages: list[tuple[str, str]] = []
        self.state = ("ready", "Ready")

    def add(self, kind: str, text: str):
        self.messages.append((kind, text))
        self.messages = self.messages[-self.MAX_MESSAGES:]
        self.app.on_message(kind, text)

    def set_state(self, state: str, text: str = ""):
        self.state = (state, text or state)

    def show_wait(self, kind: str, message: str, soft: bool):
        pass  # the pill shows the card

    def hide_wait(self):
        pass

    def set_running(self, running: bool):
        self.set_state("working" if running else "ready")

    def focus_input(self):
        self.app.open_bar()

    def apply_theme(self):
        pass

    def apply_look(self):
        pass


class PillFrame(WebFrame):
    """The floating bar at the top center: listening / working / speaking / waiting for you."""
    RADIUS = 24

    def __init__(self, app):
        tmp = wx.Frame(None)
        # 0.7.2 (his ask: "itni jagah nahi chahiye"): 440 wide for typing / Allow cards (was 560),
        # 320 for the talking blob, and never taller than 300
        self.w, self.h0, self.gap = tmp.FromDIP(440), tmp.FromDIP(64), tmp.FromDIP(10)
        self.w_compact, self.h_max = tmp.FromDIP(320), tmp.FromDIP(300)
        self.w_rows, self.h_max_rows = tmp.FromDIP(520), tmp.FromDIP(440)  # 0.8: the bar with result rows
        self.has_rows = False
        tmp.Destroy()
        super().__init__(app, "pill", (self.w, self.h0), f"{APP_NAME} status",
                         wx.STAY_ON_TOP | wx.FRAME_TOOL_WINDOW)
        self.at_top = True
        self.steps: list[str] = []
        self.mode = "done"
        self.wait = None
        self.text = ""
        self.title = APP_NAME
        self.bar = False      # Alt+Space type bar
        self.answer = ""      # the last answer, shown under the bar / pill
        self.error = False
        self._hide_call = None
        self.dismissed = False  # he pressed ✕: stay hidden until he calls Friday again (or an Allow card)
        self.Bind(wx.EVT_ACTIVATE, self._on_activate)

    def on_action(self, m):
        a = m.get("a")
        if a == "size":
            cap = self.h_max_rows if self.has_rows else self.h_max
            h = max(self.h0, min(cap, self.FromDIP(int(m.get("h") or 0))))  # page sends CSS px (DIP)
            if (self.width(), h) != tuple(self.GetSize()):
                self.SetSize((self.width(), h))
                self._place()
            return
        if a == "submit":
            text = str(m.get("text", "")).strip()
            if text:
                self.show_rows(text, [])
                self.app.submit(text)
            return
        if a == "query":  # 0.8: every keystroke in the bar
            self.app.launcher_query(str(m.get("q", ""))[:200])
            return
        if a == "pick":
            self.app.launcher_pick(str(m.get("id", "")), bool(m.get("folder")))
            return
        if a == "hide_bar":
            self.close_bar()
            return
        if a == "close":  # 0.7.2 ✕: hide now; a running task carries on (the edge glow shows it)
            self.dismiss()
            return
        super().on_action(m)

    def dismiss(self):
        self._cancel_hide()
        self.bar = False
        if self.app.loop.running or self.wait:
            self.dismissed = True
            self.Hide()
            self.app.glow_for(self)
        else:
            self.dismissed = False
            self.finish()
        try:
            self.app.speaker.stop()
        except Exception:  # noqa: BLE001
            pass

    # --- Alt+Space type bar
    def open_bar(self):
        self._cancel_hide()
        self.dismissed = False
        if not self.bar:
            self.bar = True
            self.has_rows = False
            self.post({"type": "rows", "q": "", "rows": []})
            if not (self.app.loop.running or self.wait):
                self.steps, self.answer, self.error, self.text = [], "", False, ""
                self.mode = "done"
        self._push(focus=True, set_input=True)
        self.Show()
        self.Raise()
        W.force_foreground(self.GetHandle())
        self.wv.SetFocus()
        self.post({"type": "focus"})

    def close_bar(self):
        self.bar = False
        self.has_rows = False
        if self.app.loop.running or self.wait:
            self._push()  # keep showing the task / the Allow card as the pill
        else:
            self.finish()

    def idle(self) -> bool:
        return not (self.app.loop.running or self.wait or self.mode in ("listening", "thinking", "speaking"))

    def _on_activate(self, e):
        e.Skip()
        if not e.GetActive() and self.bar and not self.app.loop.running and not self.wait:
            # clicked somewhere else: the bar goes away like a launcher
            self._cancel_hide()
            self._hide_call = wx.CallLater(700, lambda: self.close_bar() if self.bar and not self.IsActive() else None)

    def _cancel_hide(self):
        if self._hide_call:
            self._hide_call.Stop()
            self._hide_call = None

    def show_answer(self, text: str, error: bool = False, linger_ms: int = 9000):
        """The answer under the bar (stays until Esc) or under the voice pill (hides after linger_ms)."""
        self.answer, self.error = text, error
        if self.mode not in ("listening", "speaking") and not self.app.loop.running and not self.wait:
            self.mode = "error" if error else "done"
        self._push()
        if not self.bar:
            self._cancel_hide()
            self._hide_call = wx.CallLater(linger_ms, lambda: self.finish() if self.idle() and not self.bar else None)

    def apply_look(self):
        super().apply_look()
        if self.bar and self.IsActive():
            self.wv.SetFocus()  # a resize must never take the typing away from the bar

    def compact(self) -> bool:
        """The small round look: blob in the middle, one line under it (not typing, no Allow card)."""
        return not self.bar and not self.wait

    def width(self) -> int:
        if self.bar and self.has_rows:
            return self.w_rows
        return self.w_compact if self.compact() else self.w

    def show_rows(self, q: str, rows: list):
        """0.8: the result rows under the bar (empty list = none)."""
        self.has_rows = bool(rows) and self.bar
        if self.GetSize()[0] != self.width():
            self.SetSize((self.width(), self.GetSize()[1]))
            self._place()
        self.post({"type": "rows", "q": q, "rows": rows})

    def _place(self):
        area = wx.Display(0).GetClientArea()
        w, h = self.GetSize()
        x = area.x + (area.width - w) // 2
        y = area.y + self.gap if self.at_top else area.y + area.height - h - self.gap
        self.SetPosition((x, y))

    def _push(self, focus: bool = False, set_input: bool = False):
        if self.GetSize()[0] != self.width():
            self.SetSize((self.width(), self.GetSize()[1]))
        self.post({"type": "pill", "pill": {"mode": self.mode, "title": self.title, "text": self.text,
                                            "steps": self.steps[-3:], "wait": self.wait, "bar": self.bar,
                                            "compact": self.compact(),
                                            "answer": self.answer, "error": self.error, "focus": focus,
                                            "set_input": set_input}})
        self._place()
        if not self.dismissed or self.wait:
            self.show_quiet()
        self.app.glow_for(self)

    # API used by AgentApp (old StatusPill had set_text/Hide/avoid)
    def set_text(self, text: str, warn: bool = False):
        self.mode = "waiting" if warn else "working"
        self.title, self.text = f"{APP_NAME} · {'tumhari baari' if warn else 'kaam chalu'}", text
        self._push()

    def voice(self, status: str):
        mode = WU.pill_mode(UT.voice_state(status))
        if mode == "done" and self.app.loop.running:
            mode = "working"
        if mode == "listening":
            self.dismissed = False  # he called Friday
        if mode == "listening" and self.mode != "listening":
            self.text = ""  # a new turn: clear the last transcript
        self.mode, self.title = mode, f"{APP_NAME} · {status.rstrip('.…')}"
        if self.wait:  # an Allow / your-turn card stays until it is answered
            self.mode = "waiting"
        self._push()

    def transcript(self, text: str):
        self.text = text
        self._push()

    def step(self, text: str):
        self.steps.append(text.strip()[:120])
        self.steps = self.steps[-12:]
        if self.IsShown():
            self._push()

    def task(self, text: str):
        self._cancel_hide()
        self.dismissed = False
        self.steps, self.wait, self.answer, self.error = [], None, "", False
        self.mode, self.title, self.text = "working", f"{APP_NAME} · kaam chalu (Ctrl+Alt+Q = roko)", text
        self._push()

    def show_wait(self, kind: str, message: str, soft: bool):
        self.wait = {"kind": kind, "message": message, "soft": bool(soft)}
        self.mode = "waiting"
        self.title = f"{APP_NAME} · tumhari baari"
        self._push()

    def wait_done(self):
        self.wait = None
        if self.mode == "waiting":
            self.mode = "working" if self.app.loop.running else "done"
        if self.IsShown():
            self._push()

    def finish(self):
        self._cancel_hide()
        self.dismissed = False
        self.steps, self.wait, self.mode, self.bar = [], None, "done", False
        self.answer, self.error = "", False
        self.Hide()
        self.app.glow_for(self)

    def avoid(self, x: int, y: int):
        """Called from the agent thread before every click: move away if the click would hit the pill."""
        def check():
            if not self.IsShown():
                return
            r = self.GetScreenRect()
            if r.Inflate(20, 20).Contains(x, y):
                self.at_top = not self.at_top
                self._place()
        done = threading.Event()
        wx.CallAfter(lambda: (check(), done.set()))
        done.wait(1.0)


class SettingsFrame(WebFrame):
    """The main window (0.7.0): Settings with the version on top and a History page."""

    def __init__(self, app, section: str = "history"):
        tmp = wx.Frame(None)
        w, h = tmp.FromDIP(840), tmp.FromDIP(600)
        tmp.Destroy()
        super().__init__(app, "settings", (w, h), APP_NAME, 0, taskbar=True)  # in the taskbar / Alt+Tab like any app
        self.section = section
        self.CentreOnScreen()
        self.Bind(wx.EVT_CLOSE, lambda e: self.Destroy())

    def on_ready(self):
        super().on_ready()
        extra = self.app.settings_extra()
        if self.section == "welcome" or not self.app.settings.onboarded:
            self.section = "welcome"
            self.post({"type": "welcome", "welcome": self.app.welcome_state(1),
                       "header": WU.header(VERSION, extra.get("update_note", ""))})
            return
        self.post({"type": "settings", "settings": {"sections": WU.SECTIONS, "section": self.section,
                                                    "no_save": list(WU.NO_SAVE),
                                                    "header": WU.header(VERSION, extra.get("update_note", "")),
                                                    "fields": WU.schema(self.app.settings, extra)}})

    def go(self, section: str):
        if self.section == "welcome" and section != "welcome":
            return  # finish (or skip) the first-start steps first
        self.section = section
        if section == "welcome":
            self.post({"type": "welcome", "welcome": self.app.welcome_state(1)})
            return
        self.post({"type": "section", "section": section})

    def show_settings(self, section: str = "history"):
        """After the first-start steps: the normal main window."""
        self.section = section
        self.on_ready()

    def refresh_history(self):
        self.post({"type": "history", "rows": self.app.history_rows()})

    def refresh_header(self):
        self.post({"type": "header", "header": WU.header(VERSION, self.app.settings_extra().get("update_note", ""))})

    def status(self, key: str, text: str):
        if self:
            self.post({"type": "status", "key": key, "text": text})

    def toast(self, text: str):
        if self:
            self.post({"type": "toast", "text": text})

    def on_action(self, m):
        a = m.get("a")
        if a == "save":
            self.app.save_settings(m.get("values") or {})
            self.toast("Saved ✓")
        elif a == "minimize":
            self.Iconize(True)  # "–" minimises to the taskbar; ✕ closes to the tray
        elif a in ("close", "hide"):
            self.Destroy()  # frees the WebView's memory; Friday keeps running in the tray
        elif a == "action":
            self.app.settings_action(str(m.get("id")), m.get("values") or {}, self)
        elif a == "history":
            self.refresh_history()
        elif a.startswith("welcome_"):
            st = self.app.welcome_action(a, m, self)
            if st is not None:
                self.post({"type": "welcome", "welcome": st})
        else:
            super().on_action(m)


class HomeFrame(WebFrame):
    """0.9: the calm blue HUD, the main window's Home (tray click). Transcript left, Friday's orb in the
    middle, system panel right, a command bar below. Settings opens from the ⚙ button."""
    RADIUS = 18

    def __init__(self, app):
        tmp = wx.Frame(None)
        sw, sh = wx.GetDisplaySize()
        w, h = min(tmp.FromDIP(1080), int(sw * 0.9)), min(tmp.FromDIP(680), int(sh * 0.86))
        tmp.Destroy()
        super().__init__(app, "home", (w, h), APP_NAME, 0, taskbar=True)
        self.SetMinSize((min(w, 760), min(h, 520)))
        self.CentreOnScreen()
        self.Bind(wx.EVT_CLOSE, lambda e: self.Destroy())

    def on_ready(self):
        super().on_ready()
        self.post({"type": "home", "home": self.app.home_state(full=True)})
        self.post({"type": "focus"})

    def on_action(self, m):
        a = m.get("a")
        if a == "submit":
            text = str(m.get("text") or "").strip()
            if text:
                self.app.submit(text)
        elif a == "settings":
            self.app.open_settings("general")
        elif a == "minimize":
            self.Iconize(True)
        elif a in ("close", "hide"):
            self.Destroy()
        else:
            super().on_action(m)


class OrbFrame(WebFrame):
    """0.9: the small corner orb (Settings > Look). Shows while Friday listens, works or talks."""
    RADIUS = 26

    def __init__(self, app):
        tmp = wx.Frame(None)
        w, h = tmp.FromDIP(300), tmp.FromDIP(96)
        tmp.Destroy()
        super().__init__(app, "orb", (w, h), APP_NAME + " orb", wx.STAY_ON_TOP)
        x, y, aw, ah = wx.Display(0).GetClientArea()
        self.SetPosition((x + aw - w - 16, y + ah - h - 16))
        self.Bind(wx.EVT_CLOSE, lambda e: self.Hide())
        self.last = None

    def on_action(self, m):
        if m.get("a") == "open_home":
            self.app.show_chat()
        else:
            super().on_action(m)

    def set(self, mode: str, text: str):
        st = (mode, text)
        if st != self.last:
            self.last = st
            self.post({"type": "orb", "orb": {"mode": mode, "text": text[:160]}})


class Tray(wx.adv.TaskBarIcon):
    """Friday keeps running here when the windows are closed. Quit is the only way to stop it."""
    def __init__(self, app):
        super().__init__()
        self.IDS = {k: wx.NewIdRef() for k in ("open", "bar", "wake", "history", "diagnose", "update", "autostart", "quit",
                                                "settings", "brief")}
        self.app = app
        self.update_note = ""
        self.icon = wx.Icon(str(ICON), wx.BITMAP_TYPE_ICO) if ICON.exists() else wx.Icon()
        self.set_tip("Ready")
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_UP, lambda e: app.show_chat())
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_DCLICK, lambda e: app.show_chat())
        i = self.IDS
        self.Bind(wx.EVT_MENU, lambda e: app.show_chat(), id=i["open"])
        self.Bind(wx.EVT_MENU, lambda e: app.open_bar(), id=i["bar"])
        self.Bind(wx.EVT_MENU, lambda e: app.toggle_wake(), id=i["wake"])
        self.Bind(wx.EVT_MENU, lambda e: app.open_settings("history"), id=i["history"])
        self.Bind(wx.EVT_MENU, lambda e: app.open_settings("general"), id=i["settings"])
        self.Bind(wx.EVT_MENU, lambda e: app.morning_brief(manual=True), id=i["brief"])
        self.Bind(wx.EVT_MENU, lambda e: app.open_diagnostics(), id=i["diagnose"])
        self.Bind(wx.EVT_MENU, lambda e: app.check_updates(manual=True), id=i["update"])
        self.Bind(wx.EVT_MENU, lambda e: app.toggle_autostart(), id=i["autostart"])
        self.Bind(wx.EVT_MENU, lambda e: app.quit(), id=i["quit"])

    def set_tip(self, text: str):
        self.SetIcon(self.icon, f"{APP_NAME} {VERSION} · {text}"[:120])

    def CreatePopupMenu(self):  # noqa: N802 - wx API
        from . import autostart
        i, st = self.IDS, self.app.settings
        m = wx.Menu()
        m.Append(i["open"], f"{APP_NAME} kholo")
        m.Append(i["bar"], "Type karo\tAlt+Space")
        m.Append(i["settings"], "Settings")
        m.Append(i["brief"], "Aaj ka brief (mausam + calendar)")
        m.Append(i["wake"], "\"hi rovy\" sunna roko" if st.voice_on else "\"hi rovy\" sunna chalu karo")
        m.Append(i["history"], "History")
        m.Append(i["diagnose"], "Diagnose (kya dikkat hai?)")
        m.AppendSeparator()
        if self.update_note:
            m.Append(wx.ID_ANY, self.update_note).Enable(False)
        m.Append(i["update"], "Update check karo")
        m.AppendCheckItem(i["autostart"], "Windows ke saath start karo").Check(autostart.is_on())
        m.AppendSeparator()
        m.Append(i["quit"], f"{APP_NAME} band karo (Quit)")
        return m

    def notify(self, title: str, text: str):
        try:
            self.ShowBalloon(title, text, 8000)
        except Exception:  # noqa: BLE001
            pass


def env_shots() -> str:
    return os.environ.get("WINDOWSAGENT_SHOTS", "")
