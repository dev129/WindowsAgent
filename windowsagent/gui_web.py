"""Rovy's glass windows (0.6.0): wx frames that host one Edge WebView2 page each (web/rovy.html),
plus the tray icon. The app logic stays in gui.AgentApp; these classes give it the same methods the
old wx ChatFrame and StatusPill had, so either UI can run. If WebView2 is missing, gui.py falls back
to the old windows."""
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

    def __init__(self, app, view: str, size: tuple[int, int], title: str, extra_style: int = 0):
        style = wx.FRAME_NO_TASKBAR | wx.BORDER_NONE | extra_style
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
            if v == "open":
                self.app.show_chat()
            elif v in ANSWERS:
                self.app.answer(ANSWERS[v])
        elif a == "stop":
            self.app.stop("Stopped by you")
        elif a == "open":
            self.app.show_chat()

    # --- look
    def _on_size(self, e):
        e.Skip()
        wx.CallAfter(self.apply_look)

    def apply_look(self):
        if not self:
            return
        w, h = self.GetSize()
        self.glass_info = GL.apply(self.GetHandle(), self.app.glass_on(), (w, h), self.FromDIP(self.RADIUS))

    def apply_theme(self):
        self.post({"type": "look", "look": self.app.look()})
        self.apply_look()

    def show_quiet(self):
        """Show without taking the focus (the pill, a reminder)."""
        if not self.IsShown():
            self.ShowWithoutActivating()
            W.exclude_from_capture(self.GetHandle())
            self.apply_look()


class PanelFrame(WebFrame):
    """The chat panel on the right. Same methods as the old ChatFrame."""
    MAX_MESSAGES = 250

    def __init__(self, app):
        area = wx.Display(0).GetClientArea()
        tmp = wx.Frame(None)
        w, margin = tmp.FromDIP(410), tmp.FromDIP(16)
        top = tmp.FromDIP(84)  # below the floating pill, so the two never overlap
        tmp.Destroy()
        h = min(area.height - top - margin, w * 2)
        super().__init__(app, "chat", (w, h), APP_NAME,
                         wx.STAY_ON_TOP if app.settings.always_on_top else 0)
        self.SetPosition((area.x + area.width - w - margin, area.y + top))
        self.messages: list[tuple[str, str]] = []
        self.state = ("ready", "Ready")

    def on_ready(self):
        self.post({"type": "init", "look": self.app.look(), "messages": self.messages, "state": list(self.state)})
        if self.app.loop.running:
            self.post({"type": "running", "on": True})

    def on_action(self, m):
        a = m.get("a")
        if a == "submit":
            text = str(m.get("text", "")).strip()
            if text:
                self.app.submit(text)
        elif a == "mic":
            self.on_mic()
        elif a == "settings":
            self.app.open_settings()
        elif a == "hide":
            self.app.hide_chat()
        else:
            super().on_action(m)

    def on_mic(self):
        if self.state[0] in ("listening", "speaking"):
            self.app.voice.stop_live()
            self.app.speaker.stop()
            self.set_state("ready")
            return
        if self.app.settings.api_key("gemini"):
            self.app.voice.listen()
        else:
            self.add("system", "Bolne ke liye Settings mein Gemini key daalo. Tab tak Win+H se Windows voice typing chalegi.")
            self.focus_input()
            wx.CallLater(250, lambda: W.press_combo("win+h"))

    # ChatFrame API used by AgentApp
    def set_state(self, state: str, text: str = ""):
        _, label = UT.chip(state, UT.DARK)
        self.state = (state, text or label)
        self.post({"type": "state", "state": state, "label": self.state[1]})

    def add(self, kind: str, text: str):
        self.messages.append((kind, text))
        self.messages = self.messages[-self.MAX_MESSAGES:]
        self.post({"type": "msg", "kind": kind, "text": text})
        if kind == "action":
            self.app.pill_step(text)

    def show_wait(self, kind: str, message: str, soft: bool):
        self.post({"type": "wait", "kind": kind, "message": message, "soft": bool(soft)})

    def hide_wait(self):
        self.post({"type": "wait_done"})

    def set_running(self, running: bool):
        self.post({"type": "running", "on": bool(running)})
        self.set_state("working" if running else "ready")

    def focus_input(self):
        self.wv.SetFocus()
        self.post({"type": "focus"})


class PillFrame(WebFrame):
    """The floating bar at the top center: listening / working / speaking / waiting for you."""
    RADIUS = 24

    def __init__(self, app):
        tmp = wx.Frame(None)
        self.w, self.h0, self.gap = tmp.FromDIP(560), tmp.FromDIP(64), tmp.FromDIP(10)
        tmp.Destroy()
        super().__init__(app, "pill", (self.w, self.h0), f"{APP_NAME} status",
                         wx.STAY_ON_TOP | wx.FRAME_TOOL_WINDOW)
        self.at_top = True
        self.steps: list[str] = []
        self.mode = "done"
        self.wait = None
        self.text = ""
        self.title = APP_NAME

    def on_action(self, m):
        if m.get("a") == "size":
            h = max(self.h0, min(self.FromDIP(420), int(m.get("h") or 0)))
            if h != self.GetSize()[1]:
                self.SetSize((self.w, h))
                self._place()
            return
        super().on_action(m)

    def _place(self):
        area = wx.Display(0).GetClientArea()
        w, h = self.GetSize()
        x = area.x + (area.width - w) // 2
        y = area.y + self.gap if self.at_top else area.y + area.height - h - self.gap
        self.SetPosition((x, y))

    def _push(self):
        self.post({"type": "pill", "pill": {"mode": self.mode, "title": self.title, "text": self.text,
                                            "steps": self.steps[-4:], "wait": self.wait}})
        self._place()
        self.show_quiet()

    # API used by AgentApp (old StatusPill had set_text/Hide/avoid)
    def set_text(self, text: str, warn: bool = False):
        self.mode = "waiting" if warn else "working"
        self.title, self.text = f"{APP_NAME} · {'tumhari baari' if warn else 'kaam chalu'}", text
        self._push()

    def voice(self, status: str):
        mode = WU.pill_mode(UT.voice_state(status))
        if mode == "done" and self.app.loop.running:
            mode = "working"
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
        self.steps, self.wait = [], None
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
        self.steps, self.wait, self.mode = [], None, "done"
        self.Hide()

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
    def __init__(self, app, section: str = "general"):
        tmp = wx.Frame(None)
        w, h = tmp.FromDIP(820), tmp.FromDIP(580)
        tmp.Destroy()
        super().__init__(app, "settings", (w, h), f"{APP_NAME} settings", wx.STAY_ON_TOP)
        self.section = section
        self.CentreOnScreen()
        self.Bind(wx.EVT_CLOSE, lambda e: self.Destroy())

    def on_ready(self):
        super().on_ready()
        self.post({"type": "settings", "settings": {"sections": WU.SECTIONS, "section": self.section,
                                                    "fields": WU.schema(self.app.settings, self.app.settings_extra())}})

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
            self.Destroy()
        elif a in ("close", "hide"):
            self.Destroy()
        elif a == "action":
            self.app.settings_action(str(m.get("id")), m.get("values") or {}, self)
        else:
            super().on_action(m)


class Tray(wx.adv.TaskBarIcon):
    """Rovy keeps running here when the windows are closed. Quit is the only way to stop it."""
    def __init__(self, app):
        super().__init__()
        self.IDS = {k: wx.NewIdRef() for k in ("open", "talk", "wake", "settings", "update", "autostart", "quit")}
        self.app = app
        self.update_note = ""
        self.icon = wx.Icon(str(ICON), wx.BITMAP_TYPE_ICO) if ICON.exists() else wx.Icon()
        self.set_tip("Ready")
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_UP, lambda e: app.show_chat())
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_DCLICK, lambda e: app.show_chat())
        i = self.IDS
        self.Bind(wx.EVT_MENU, lambda e: app.show_chat(), id=i["open"])
        self.Bind(wx.EVT_MENU, lambda e: app.voice.listen(), id=i["talk"])
        self.Bind(wx.EVT_MENU, lambda e: app.toggle_wake(), id=i["wake"])
        self.Bind(wx.EVT_MENU, lambda e: app.open_settings(), id=i["settings"])
        self.Bind(wx.EVT_MENU, lambda e: app.check_updates(manual=True), id=i["update"])
        self.Bind(wx.EVT_MENU, lambda e: app.toggle_autostart(), id=i["autostart"])
        self.Bind(wx.EVT_MENU, lambda e: app.quit(), id=i["quit"])

    def set_tip(self, text: str):
        self.SetIcon(self.icon, f"{APP_NAME} {VERSION} · {text}"[:120])

    def CreatePopupMenu(self):  # noqa: N802 - wx API
        from . import autostart
        i, st = self.IDS, self.app.settings
        m = wx.Menu()
        m.Append(i["open"], f"{APP_NAME} kholo\tCtrl+Alt+Space")
        m.Append(i["talk"], "Abhi baat karo\tCtrl+Alt+J")
        m.Append(i["wake"], "Wake word roko" if st.voice_on else "Wake word chalu karo")
        m.Append(i["settings"], "Settings")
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
