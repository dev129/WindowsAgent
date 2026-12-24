"""L4: Friday's windows (glass WebView UI in gui_web.py, the old wx chat window as a fallback), the tray, the status pill, hotkeys, voice, reminders and settings (wxPython).

Glass UI (0.7.0):
Alt+Space       type bar at the top (Ctrl+Alt+Space too)   "hi rovy" / "hey rovy"  voice
Ctrl+Alt+Q      stop the agent (also: Esc twice, moving the mouse yourself, "hi rovy stop")
Start menu / tray click  the main window (Settings + History)
Old plain windows: Ctrl+Alt+Space chat, Ctrl+Alt+J talk.
Mouse to the top-left corner of the screen  emergency stop"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path

import wx

from . import APP_NAME, VERSION
from . import autostart as AS, glass as GL, history as HI, sysaccess as SA, webui as WU
from . import gate as G
from . import diagnose as D
from . import guide as GM, timing as TM
from . import launcher as LN
from . import instant as I
from . import live as L, tools as T, ui_theme as UT, updater, voice as V, winapi as W, wsclient
from .agent import AgentLoop
from .app09 import App09
from .app100 import App100
from .gcal import CalendarClient, CalendarError, GoogleAuth, read_client_file
from .config import DEFAULT_MODELS, EFFORTS, LANGUAGES, NEEDS_KEY, PROVIDERS, Settings, app_dir
from .interrupt import InterruptWatcher
from .layouts import WindowArranger
from .llm import OllamaClient
from .mcp_client import MCP_PRESETS, McpHub, add_preset, node_version, write_template
from .overlay import OverlayWindow
from .memory import MemoryStore
from .reminders import ReminderService, ReminderStore
from .skills import SkillLibrary

HK_SHOW, HK_STOP, HK_TALK, HK_BAR = 101, 102, 103, 104
OPEN_REQUEST = "open-request"  # a second start touches this file; the running Friday opens its window
STOP_WORDS = {"stop", "ruko", "ruk jao", "bas", "band karo", "cancel", "stop karo", "rehne do"}
COLORS = {"user": wx.Colour(30, 90, 200), "agent": wx.Colour(20, 20, 20), "action": wx.Colour(110, 110, 110),
          "system": wx.Colour(140, 90, 0), "error": wx.Colour(190, 30, 30)}
PREFIX = {"user": "You: ", "agent": "Agent: ", "action": "  › ", "system": "  · ", "error": "  ! "}


def launch_command() -> list[str]:
    """How to start this app again (start with Windows, desktop shortcut, restart after update)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    run = updater.app_root() / "run.pyw"
    return [str(pyw if pyw.exists() else exe), str(run)]


# ---------------------------------------------------------------------- status pill

class StatusPill(wx.Frame):
    def __init__(self):
        super().__init__(None, title=f"{APP_NAME} status",
                         style=wx.STAY_ON_TOP | wx.FRAME_NO_TASKBAR | wx.BORDER_NONE | wx.FRAME_TOOL_WINDOW)
        self.SetBackgroundColour(wx.Colour(25, 25, 25))
        self.label = wx.StaticText(self, label="")
        self.label.SetForegroundColour(wx.WHITE)
        self.label.SetFont(wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        s = wx.BoxSizer()
        s.Add(self.label, 0, wx.ALL, 8)
        self.SetSizer(s)
        self.at_top = True
        self.label.Bind(wx.EVT_LEFT_DOWN, lambda e: wx.GetApp().show_chat())
        self.Bind(wx.EVT_LEFT_DOWN, lambda e: wx.GetApp().show_chat())

    def set_text(self, text: str, warn: bool = False):
        self.SetBackgroundColour(wx.Colour(170, 90, 0) if warn else wx.Colour(25, 25, 25))
        self.label.SetLabel(text[:90])
        self.Fit()
        self._place()
        if not self.IsShown():
            self.ShowWithoutActivating()
            W.exclude_from_capture(self.GetHandle())
        self.Refresh()

    # same API as gui_web.PillFrame
    def voice(self, t: str):
        self.set_text(f"{APP_NAME} · " + t)

    def transcript(self, text: str):
        pass

    def step(self, text: str):
        pass

    def task(self, text: str):
        pass

    def show_wait(self, kind: str, message: str, soft: bool):
        if kind == "handoff":
            self.set_text("Your turn: " + message + " · press Continue in chat (Ctrl+Alt+Space)", True)

    def wait_done(self):
        pass

    def finish(self):
        self.Hide()

    def apply_theme(self):
        pass

    def _place(self):
        area = wx.Display(0).GetClientArea()
        w, h = self.GetSize()
        x = area.x + (area.width - w) // 2
        y = area.y + 6 if self.at_top else area.y + area.height - h - 6
        self.SetPosition((x, y))

    def avoid(self, x: int, y: int):
        """Called (from the agent thread) before every click: move away if the click would hit us."""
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


# ---------------------------------------------------------------------- chat window

class ChatFrame(wx.Frame):
    MAX_MESSAGES = 250
    QUICK = (("Aaj ka schedule", "aaj ka schedule"), ("Tile windows", "tile all windows"),
             ("Battery", "battery kitni hai"))

    def __init__(self, app: "AgentApp"):
        import wx.html
        style = wx.DEFAULT_FRAME_STYLE | (wx.STAY_ON_TOP if app.settings.always_on_top else 0)
        super().__init__(None, title=f"{APP_NAME} {VERSION}", size=(460, 680), style=style)
        self.app = app
        self.messages: list[tuple[str, str]] = []
        self.state = "ready"
        ico = Path(__file__).resolve().parent / "assets" / "icon.ico"
        if ico.exists():
            self.SetIcon(wx.Icon(str(ico), wx.BITMAP_TYPE_ICO))
        self.SetMinSize((380, 480))
        p = self.panel = wx.Panel(self)
        ui = wx.Font(10, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL, faceName="Segoe UI")
        p.SetFont(ui)

        # header: icon, name, status chip
        self.header = wx.Panel(p)
        png = Path(__file__).resolve().parent / "assets" / "icon.png"
        self.logo = None
        if png.exists():
            img = wx.Image(str(png)).Scale(28, 28, wx.IMAGE_QUALITY_HIGH)
            self.logo = wx.StaticBitmap(self.header, bitmap=wx.Bitmap(img))
        self.title = wx.StaticText(self.header, label=APP_NAME)
        self.title.SetFont(wx.Font(12, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD, faceName="Segoe UI"))
        self.subtitle = wx.StaticText(self.header, label=f"v{VERSION} · Gemini")
        self.chip = wx.StaticText(self.header, label="  Ready  ", style=wx.ALIGN_CENTRE_HORIZONTAL)
        self.chip.SetFont(wx.Font(9, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD, faceName="Segoe UI"))
        self.btn_settings = wx.Button(self.header, label="⚙", size=(34, 30), style=wx.BORDER_NONE)
        self.btn_settings.SetToolTip("Settings")
        hs = wx.BoxSizer()
        if self.logo:
            hs.Add(self.logo, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        ts = wx.BoxSizer(wx.VERTICAL)
        ts.Add(self.title, 0)
        ts.Add(self.subtitle, 0)
        hs.Add(ts, 0, wx.ALIGN_CENTER_VERTICAL)
        hs.AddStretchSpacer()
        hs.Add(self.chip, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        hs.Add(self.btn_settings, 0, wx.ALIGN_CENTER_VERTICAL)
        hb = wx.BoxSizer()
        hb.Add(hs, 1, wx.EXPAND | wx.ALL, 10)
        self.header.SetSizer(hb)

        # conversation
        self.log = wx.html.HtmlWindow(p, style=wx.html.HW_SCROLLBAR_AUTO | wx.BORDER_NONE)
        self.log.SetStandardFonts(10, "Segoe UI")
        self.log.Bind(wx.html.EVT_HTML_LINK_CLICKED, self._on_link)

        # wait bar: shown while the agent waits for you
        self.wait_panel = wx.Panel(p)
        self.wait_text = wx.StaticText(self.wait_panel, label="")
        self.btn_continue = wx.Button(self.wait_panel, label="Continue (I'm done)")
        self.btn_safe = wx.Button(self.wait_panel, label="Screen is safe")
        self.btn_allow = wx.Button(self.wait_panel, label="Allow")
        self.btn_deny = wx.Button(self.wait_panel, label="Deny")
        ws = wx.BoxSizer(wx.VERTICAL)
        ws.Add(self.wait_text, 0, wx.ALL | wx.EXPAND, 8)
        bs = wx.BoxSizer()
        for b in (self.btn_continue, self.btn_safe, self.btn_allow, self.btn_deny):
            bs.Add(b, 0, wx.RIGHT, 6)
        ws.Add(bs, 0, wx.LEFT | wx.BOTTOM, 8)
        self.wait_panel.SetSizer(ws)
        self.wait_panel.Hide()

        # quick actions
        self.quick = []
        qs = wx.BoxSizer()
        for label, cmd in self.QUICK:
            b = wx.Button(p, label=label, style=wx.BU_EXACTFIT)
            b.Bind(wx.EVT_BUTTON, lambda e, c=cmd: self.app.submit(c))
            self.quick.append(b)
            qs.Add(b, 0, wx.RIGHT, 6)

        # input row
        self.input = wx.TextCtrl(p, style=wx.TE_PROCESS_ENTER, size=(-1, 34))
        self.input.SetHint("Kya karna hai? Likho ya 🎙 dabao…")
        self.btn_mic = wx.Button(p, label="🎙", size=(40, 34))
        self.btn_mic.SetToolTip("Bolo (Ctrl+Alt+J)")
        self.btn_send = wx.Button(p, label="➤", size=(40, 34))
        self.btn_send.SetToolTip("Send")
        self.btn_stop = wx.Button(p, label="■ Stop", size=(-1, 34))
        self.btn_stop.Hide()
        row = wx.BoxSizer()
        row.Add(self.input, 1, wx.EXPAND | wx.RIGHT, 6)
        row.Add(self.btn_mic, 0, wx.RIGHT, 4)
        row.Add(self.btn_send, 0, wx.RIGHT, 4)
        row.Add(self.btn_stop, 0)
        self.hint = wx.StaticText(p, label="Ctrl+Alt+Space = chat · Ctrl+Alt+J = bolo · Esc do baar = ruko")

        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(self.header, 0, wx.EXPAND)
        s.Add(self.log, 1, wx.EXPAND)
        s.Add(self.wait_panel, 0, wx.EXPAND | wx.ALL, 8)
        s.Add(qs, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 10)
        s.Add(self.hint, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        p.SetSizer(s)

        self.input.Bind(wx.EVT_TEXT_ENTER, self.on_send)
        self.btn_send.Bind(wx.EVT_BUTTON, self.on_send)
        self.btn_mic.Bind(wx.EVT_BUTTON, self.on_mic)
        self.btn_stop.Bind(wx.EVT_BUTTON, lambda e: app.stop())
        self.btn_settings.Bind(wx.EVT_BUTTON, lambda e: SettingsDialog(self, app).ShowModal())
        self.btn_continue.Bind(wx.EVT_BUTTON, lambda e: app.answer(G.CONTINUE))
        self.btn_safe.Bind(wx.EVT_BUTTON, lambda e: app.answer(G.SAFE_OVERRIDE))
        self.btn_allow.Bind(wx.EVT_BUTTON, lambda e: app.answer(G.ALLOW))
        self.btn_deny.Bind(wx.EVT_BUTTON, lambda e: app.answer(G.DENY))
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Bind(wx.EVT_HOTKEY, lambda e: app.show_chat(from_hotkey=True), id=HK_SHOW)
        self.Bind(wx.EVT_HOTKEY, lambda e: app.stop("Stopped with Ctrl+Alt+Q"), id=HK_STOP)
        self.Bind(wx.EVT_HOTKEY, lambda e: app.voice.listen(), id=HK_TALK)
        self.apply_theme()

    # --- look
    def apply_theme(self):
        pal = self.pal = UT.palette(self.app.settings.theme, UT.system_prefers_dark())
        c = lambda h: wx.Colour(h)  # noqa: E731
        self.panel.SetBackgroundColour(c(pal["bg"]))
        self.header.SetBackgroundColour(c(pal["panel"]))
        for w in (self.title,):
            w.SetForegroundColour(c(pal["text"]))
        for w in (self.subtitle, self.hint):
            w.SetForegroundColour(c(pal["muted"]))
        self.btn_settings.SetBackgroundColour(c(pal["panel"]))
        self.btn_settings.SetForegroundColour(c(pal["text"]))
        self.input.SetBackgroundColour(c(pal["input_bg"]))
        self.input.SetForegroundColour(c(pal["text"]))
        self.wait_panel.SetBackgroundColour(c("#5A3A12" if pal["dark"] else "#FFF3CD"))
        self.wait_text.SetForegroundColour(c(pal["text"]))
        self.set_state(self.state)
        self._render()
        self.panel.Refresh()

    def set_state(self, state: str, text: str = ""):
        self.state = state
        bg, label = UT.chip(state, getattr(self, "pal", UT.LIGHT))
        self.chip.SetBackgroundColour(wx.Colour(bg))
        self.chip.SetForegroundColour(wx.WHITE)
        self.chip.SetLabel(f"  ● {text or label}  "[:40])
        self.header.Layout()
        self.btn_mic.SetLabel("■" if state in ("listening", "speaking") else "🎙")

    def _render(self):
        self.log.SetPage(UT.page_html(self.messages, self.pal))
        self.log.Scroll(0, self.log.GetScrollRange(wx.VERTICAL))

    def _on_link(self, e):
        href = e.GetLinkInfo().GetHref()
        if href.startswith(("https://", "http://")):
            import webbrowser
            webbrowser.open(href)

    def add(self, kind: str, text: str):
        self.messages.append((kind, text))
        if len(self.messages) > self.MAX_MESSAGES:
            self.messages = self.messages[-self.MAX_MESSAGES:]
            self._render()
            return
        self.log.AppendToPage(UT.message_html(kind, text, self.pal))
        self.log.Scroll(0, self.log.GetScrollRange(wx.VERTICAL))

    def show_wait(self, kind: str, message: str, soft: bool):
        for b in (self.btn_continue, self.btn_safe, self.btn_allow, self.btn_deny):
            b.Hide()
        if kind == "handoff":
            self.wait_text.SetLabel("Your turn: " + message + "\nI'm not reading the screen. Do it yourself, then press Continue.")
            self.btn_continue.Show()
            if soft:
                self.btn_safe.Show()
        elif kind == "confirm":
            self.wait_text.SetLabel("Allow this?\n" + message)
            self.btn_allow.Show()
            self.btn_deny.Show()
        else:
            self.wait_text.SetLabel("Question: " + message + "\nType your answer below and press Send.")
        self.wait_text.Wrap(self.GetClientSize().width - 30)
        self.wait_panel.Show()
        self.wait_panel.GetParent().Layout()
        if kind == "ask":
            self.input.SetFocus()

    def hide_wait(self):
        self.wait_panel.Hide()
        self.wait_panel.GetParent().Layout()

    def set_running(self, running: bool):
        self.btn_stop.Show(running)
        self.btn_send.Show(not running)
        self.set_state("working" if running else "ready")
        self.panel.Layout()

    def on_send(self, _e):
        text = self.input.GetValue().strip()
        if not text:
            return
        self.input.SetValue("")
        self.app.submit(text)

    def on_mic(self, _e):
        # Our own voice (Gemini Live or speech-to-text). Without a Gemini key, fall back to
        # Windows voice typing (Win+H), which types into the focused box.
        if self.state in ("listening", "speaking"):
            self.app.voice.stop_live()
            self.app.speaker.stop()
            self.set_state("ready")
            return
        if self.app.settings.api_key("gemini"):
            self.app.voice.listen()
            return
        self.input.SetFocus()
        wx.CallLater(150, lambda: W.press_combo("win+h"))

    def focus_input(self):
        self.input.SetFocus()

    def on_close(self, e):
        if e.CanVeto():  # Friday keeps running in the tray; Quit is in the tray menu
            e.Veto()
            self.app.hide_chat()
            return
        e.Skip()


# ---------------------------------------------------------------------- settings

class SettingsDialog(wx.Dialog):
    def __init__(self, parent, app: "AgentApp"):
        super().__init__(parent, title="Settings", style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.app = app
        st = app.settings
        nb = self.nb = wx.Notebook(self)
        p = wx.Panel(nb)
        nb.AddPage(p, "General")
        g = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        g.AddGrowableCol(1)

        def row(label, ctrl):
            g.Add(wx.StaticText(p, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            g.Add(ctrl, 1, wx.EXPAND)
            return ctrl

        labels = {"gemini": "Gemini (Google, free tier)", "claude": "Claude (Anthropic, paid)",
                  "ollama": "Ollama (runs on this laptop, no key)"}
        self.provider = row("AI provider", wx.Choice(p, choices=[labels[x] for x in PROVIDERS]))
        self.provider.SetSelection(PROVIDERS.index(st.provider))
        self.key_claude = row("Claude API key", wx.TextCtrl(p, style=wx.TE_PASSWORD))
        self.key_claude.SetHint("saved" if st.api_key("claude") else "sk-ant-…")
        self.model_claude = row("Claude model", wx.TextCtrl(p, value=st.model("claude")))
        self.key_gemini = row("Gemini API key", wx.TextCtrl(p, style=wx.TE_PASSWORD))
        self.key_gemini.SetHint("saved" if st.api_key("gemini") else "AIza…")
        self.model_gemini = row("Gemini model", wx.TextCtrl(p, value=st.model("gemini")))
        self.model_ollama = row("Ollama model", wx.TextCtrl(p, value=st.model("ollama")))
        self.ollama_url = row("Ollama address", wx.TextCtrl(p, value=st.ollama_url))
        self.num_ctx = row("Ollama context (tokens)", wx.SpinCtrl(p, min=2048, max=65536, initial=st.num_ctx))
        self.effort = row("Thinking effort", wx.Choice(p, choices=list(EFFORTS)))
        self.effort.SetStringSelection(st.effort)
        self.steps = row("Max steps per task", wx.SpinCtrl(p, min=5, max=150, initial=st.max_steps))
        self.shots = row("", wx.CheckBox(p, label="Send screenshots too (more accurate, costs more)"))
        self.shots.SetValue(st.screenshots)
        self.theme = row("Look", wx.Choice(p, choices=["Same as Windows", "Light", "Dark"]))
        self.theme.SetSelection(["auto", "light", "dark"].index(st.theme))
        self.glassui = row("", wx.CheckBox(p, label="Naya glass look (Friday restart ke baad)"))
        self.glassui.SetValue(st._get("ui", "web") != "classic")
        self.ontop = row("", wx.CheckBox(p, label="Chat window always on top"))
        self.ontop.SetValue(st.always_on_top)
        self.autostart = row("", wx.CheckBox(p, label="Start with Windows"))
        self.autostart.SetValue(is_autostart())
        self.autoupd = row("", wx.CheckBox(p, label="Install updates automatically"))
        self.autoupd.SetValue(st.auto_update)
        self.sites = row("Extra sites I handle myself\n(comma separated)",
                         wx.TextCtrl(p, value=st.extra_hard_sites_text, style=wx.TE_MULTILINE, size=(-1, 60)))

        note = wx.StaticText(p, label="Keys are encrypted with your Windows login (DPAPI) and stay on this laptop.\n"
                                      "Leave a key box empty to keep the saved key.")
        note.SetForegroundColour(wx.Colour(90, 90, 90))
        btn_short = wx.Button(p, label="Desktop shortcut")
        btn_upd = wx.Button(p, label="Check for updates")
        btn_clear = wx.Button(p, label="Delete saved keys")
        btn_ollama = wx.Button(p, label="Check Ollama")
        btn_ollama.Bind(wx.EVT_BUTTON, self.on_check_ollama)
        btn_short.Bind(wx.EVT_BUTTON, lambda e: self._msg(make_desktop_shortcut()))
        btn_upd.Bind(wx.EVT_BUTTON, lambda e: app.check_updates(manual=True))
        btn_clear.Bind(wx.EVT_BUTTON, self.on_clear)
        tools = wx.BoxSizer()
        for b in (btn_ollama, btn_short, btn_upd, btn_clear):
            tools.Add(b, 0, wx.RIGHT, 6)

        ps = wx.BoxSizer(wx.VERTICAL)
        ps.Add(g, 0, wx.EXPAND | wx.ALL, 10)
        ps.Add(note, 0, wx.LEFT | wx.RIGHT, 10)
        ps.Add(tools, 0, wx.ALL, 10)
        p.SetSizer(ps)

        # --- page 2: voice and Jarvis features
        v = wx.Panel(nb)
        nb.AddPage(v, "Voice")
        g2 = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        g2.AddGrowableCol(1)

        def row2(label, ctrl):
            g2.Add(wx.StaticText(v, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            g2.Add(ctrl, 1, wx.EXPAND)
            return ctrl

        self.engine = row2("Voice engine", wx.Choice(v, choices=["Live: speech-to-speech (fast)",
                                                                  "Classic: speech-to-text + voice"]))
        self.engine.SetSelection(0 if st.voice_engine == "live" else 1)
        self.live_model = row2("Live model", wx.TextCtrl(v, value=st.live_model))
        self.barge_in = row2("", wx.CheckBox(v, label="Let me interrupt it by talking (use headphones)"))
        self.barge_in.SetValue(st.live_barge_in)
        self.voice_on = row2("", wx.CheckBox(v, label="Listen for the wake word"))
        self.voice_on.SetValue(st.voice_on)
        self.voice_replies = row2("", wx.CheckBox(v, label="Speak replies and reminders out loud"))
        self.voice_replies.SetValue(st.voice_replies)
        self.wake = row2("Wake words\n(comma separated)", wx.TextCtrl(v, value=st.wake_phrases_text))
        self.lang = row2("Reply language\n(auto = same as you)", wx.Choice(v, choices=list(LANGUAGES)))
        self.lang.SetStringSelection(st.reply_language)
        self.voice_model = row2("Speech-to-text model", wx.TextCtrl(v, value=st.voice_model))
        self.tts_model = row2("Voice (TTS) model", wx.TextCtrl(v, value=st.tts_model))
        self.tts_voice = row2("Voice name", wx.TextCtrl(v, value=st.tts_voice))
        self.checkpoint = row2("Ask \"aage badhu?\" every\n(steps, 0 = never)",
                               wx.SpinCtrl(v, min=0, max=150, initial=st.checkpoint_steps))
        self.user_stop = row2("", wx.CheckBox(v, label="Stop when I press Esc twice or move the mouse"))
        self.user_stop.SetValue(st.user_stop)
        self.follow_up = row2("Follow-up listening\n(seconds after a spoken\nreply, 0 = off)",
                              wx.SpinCtrl(v, min=0, max=20, initial=st.follow_up_s))
        self.speed = row2("Speed mode", wx.Choice(v, choices=["default", "fast (fewer checks)"]))
        self.speed.SetSelection(1 if st.speed == "fast" else 0)
        self.custom = row2("Custom instructions\n(always followed)",
                           wx.TextCtrl(v, value=st.custom_instructions, style=wx.TE_MULTILINE, size=(-1, 70)))
        self.custom.SetHint("e.g. Mujhe hamesha Chrome mein kholna. Replies bahut chhote rakhna.")
        hint = wx.StaticText(v, label="Voice uses your Gemini key (online). Wake word uses Windows' own speech engine,\n"
                                      "so nothing is downloaded. Ctrl+Alt+J or the Mic button = talk now.\n"
                                      "Your skills: %APPDATA%\\Friday\\skills\\<name>\\SKILL.md")
        hint.SetForegroundColour(wx.Colour(90, 90, 90))
        vs = wx.BoxSizer(wx.VERTICAL)
        vs.Add(g2, 0, wx.EXPAND | wx.ALL, 10)
        vs.Add(hint, 0, wx.ALL, 10)
        v.SetSizer(vs)

        # --- page 3: Google Calendar
        c = wx.Panel(nb)
        nb.AddPage(c, "Calendar")
        self.cal_status = wx.StaticText(c, label="")
        self.btn_client = wx.Button(c, label="Choose OAuth client file (.json)…")
        self.btn_connect = wx.Button(c, label="Connect Google Calendar")
        self.btn_disconnect = wx.Button(c, label="Disconnect")
        self.btn_client.Bind(wx.EVT_BUTTON, self.on_client_file)
        self.btn_connect.Bind(wx.EVT_BUTTON, self.on_connect)
        self.btn_disconnect.Bind(wx.EVT_BUTTON, self.on_disconnect)
        chelp = wx.StaticText(c, label="One-time setup is in SETUP.md (Google Cloud > Desktop OAuth client).\n"
                                       "You sign in yourself in your browser; the app never sees your password.\n"
                                       "Only the calendar.events permission is asked. New events have no guests.\n"
                                       "Every create / move / delete asks for your Allow first.")
        chelp.SetForegroundColour(wx.Colour(90, 90, 90))
        cs = wx.BoxSizer(wx.VERTICAL)
        cs.Add(self.cal_status, 0, wx.ALL, 10)
        for b in (self.btn_client, self.btn_connect, self.btn_disconnect):
            cs.Add(b, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        cs.Add(chelp, 0, wx.ALL, 10)
        c.SetSizer(cs)
        self._cal_refresh()

        # --- page 4: MCP servers
        m = wx.Panel(nb)
        nb.AddPage(m, "MCP")
        self.mcp_status = wx.StaticText(m, label=app.mcp_summary())
        self.preset = wx.Choice(m, choices=[p["label"] for p in MCP_PRESETS.values()])
        self.preset.SetSelection(0)
        b_add = wx.Button(m, label="Add")
        b_node = wx.Button(m, label="Check Node.js")
        b_open = wx.Button(m, label="Open mcp.json")
        b_reload = wx.Button(m, label="Reload MCP servers")
        b_add.Bind(wx.EVT_BUTTON, self.on_mcp_add)
        b_node.Bind(wx.EVT_BUTTON, self.on_node_check)
        b_open.Bind(wx.EVT_BUTTON, self.on_mcp_open)
        b_reload.Bind(wx.EVT_BUTTON, self.on_mcp_reload)
        add_row = wx.BoxSizer()
        add_row.Add(wx.StaticText(m, label="Add a server:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        add_row.Add(self.preset, 1, wx.RIGHT, 6)
        add_row.Add(b_add, 0)
        btns = wx.BoxSizer()
        for b in (b_node, b_open, b_reload):
            btns.Add(b, 0, wx.RIGHT, 6)
        mhelp = wx.StaticText(m, label="MCP servers give the agent extra tools. Pick one above and press Add:\n"
                                       "· Files: read/write only inside the folder you choose\n"
                                       "· Memory: a notes graph the agent can keep\n"
                                       "· Browser (Playwright): its own browser; first run downloads ~150 MB\n"
                                       "Needs Node.js. Each server is a process (~115 MB RAM), so keep 1-2.\n"
                                       "A tool that isn't read-only asks for your Allow every time.\n"
                                       "Others: Open mcp.json (Claude Desktop format). Tokens only there, never in chat.")
        mhelp.SetForegroundColour(wx.Colour(90, 90, 90))
        ms = wx.BoxSizer(wx.VERTICAL)
        ms.Add(self.mcp_status, 0, wx.ALL, 10)
        ms.Add(add_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        ms.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        ms.Add(mhelp, 0, wx.ALL, 10)
        m.SetSizer(ms)

        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(nb, 1, wx.EXPAND | wx.ALL, 6)
        s.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(s)
        self.SetMinSize((520, -1))
        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)

    def _msg(self, text):
        wx.MessageBox(text, APP_NAME, parent=self)

    def on_mcp_add(self, e):
        key = list(MCP_PRESETS)[self.preset.GetSelection()]
        folder = ""
        if MCP_PRESETS[key].get("needs_folder"):
            d = wx.DirDialog(self, "Kaunsa folder share karna hai? (sirf yahi folder padh/likh payega)",
                             defaultPath=os.path.expanduser("~\\Documents"))
            if d.ShowModal() != wx.ID_OK:
                return
            folder = d.GetPath()
        name = add_preset(self.app.mcp.path, key, folder)
        self.mcp_status.SetLabel(f"Added \"{name}\". Starting it…")
        self.on_mcp_reload(None)

    def on_node_check(self, e):
        v = node_version()
        self._msg(f"Node.js {v} mila ✓ MCP servers chal sakte hain." if v else
                  "Node.js nahi mila. https://nodejs.org se LTS install karo, phir Friday restart karo.")

    def on_mcp_open(self, e):
        path = self.app.mcp.path
        write_template(path)
        os.startfile(str(path))  # opens in the default editor (Notepad)

    def on_mcp_reload(self, e):
        if self.app.loop.running:
            self._msg("Task chal raha hai. Khatam hone ke baad reload karo.")
            return
        self.mcp_status.SetLabel("Starting MCP servers…")
        self.app.start_mcp(done=lambda: wx.CallAfter(self._mcp_done))

    def _mcp_done(self):
        if self:
            self.mcp_status.SetLabel(self.app.mcp_summary())
            self.Layout()

    def _cal_refresh(self):
        a = self.app.gauth
        if a.connected:
            self.cal_status.SetLabel("Google Calendar: connected ✓")
        elif a.client():
            self.cal_status.SetLabel("Client file saved. Now click Connect and sign in.")
        else:
            self.cal_status.SetLabel("Google Calendar: not set up.")
        self.btn_connect.Enable(bool(a.client()))
        self.btn_disconnect.Enable(a.connected)

    def on_client_file(self, _e):
        with wx.FileDialog(self, "Google OAuth client file", wildcard="JSON (*.json)|*.json",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as fd:
            if fd.ShowModal() != wx.ID_OK:
                return
            try:
                cid, sec = read_client_file(Path(fd.GetPath()).read_text("utf-8"))
            except (OSError, ValueError, CalendarError) as ex:
                self._msg(f"Ye file nahi chali: {ex}")
                return
            self.app.gauth.set_client(cid, sec)
            self._cal_refresh()

    def on_connect(self, _e):
        import webbrowser
        self.cal_status.SetLabel("Browser mein sign in karo (5 min tak wait karunga)…")
        self.btn_connect.Disable()

        def work():
            try:
                self.app.gauth.connect_interactive(webbrowser.open)
                msg = "Google Calendar connect ho gaya. Ab bolo: \"aaj ka schedule\"."
            except CalendarError as ex:
                msg = str(ex)
            wx.CallAfter(self.app.frame.add, "system", msg)
            wx.CallAfter(lambda: self and self._cal_refresh())
        threading.Thread(target=work, name="gcal-connect", daemon=True).start()

    def on_disconnect(self, _e):
        self.app.gauth.disconnect()
        self._cal_refresh()

    def on_check_ollama(self, _e):
        try:
            models = OllamaClient.installed_models(self.ollama_url.GetValue())
        except Exception:
            self._msg("Ollama isn't running at that address.\nInstall it from ollama.com, open it once, then run:\n"
                      f"ollama pull {DEFAULT_MODELS['ollama']}")
            return
        want = self.model_ollama.GetValue().strip()
        have = want in models or (":" not in want and f"{want}:latest" in models)
        self._msg("Ollama is running.\nModels on this laptop: " + (", ".join(models) or "none yet") +
                  ("" if have else f"\n\n'{want}' isn't downloaded yet. Run in a terminal:\nollama pull {want}"))

    def on_clear(self, _e):
        self.app.settings.set_api_key("claude", None)
        self.app.settings.set_api_key("gemini", None)
        self.key_claude.SetHint("sk-ant-…")
        self.key_gemini.SetHint("AIza…")
        self._msg("Saved keys deleted.")

    def on_ok(self, e):
        st = self.app.settings
        st.provider = PROVIDERS[self.provider.GetSelection()]
        if self.key_claude.GetValue().strip():
            st.set_api_key("claude", self.key_claude.GetValue())
        if self.key_gemini.GetValue().strip():
            st.set_api_key("gemini", self.key_gemini.GetValue())
        st.set_model("claude", self.model_claude.GetValue() or DEFAULT_MODELS["claude"])
        st.set_model("gemini", self.model_gemini.GetValue() or DEFAULT_MODELS["gemini"])
        st.set_model("ollama", self.model_ollama.GetValue() or DEFAULT_MODELS["ollama"])
        st.ollama_url = self.ollama_url.GetValue()
        st.num_ctx = self.num_ctx.GetValue()
        st.effort = self.effort.GetStringSelection() or "low"
        st.max_steps = self.steps.GetValue()
        st.screenshots = self.shots.GetValue()
        st.always_on_top = self.ontop.GetValue()
        st._set("ui", "web" if self.glassui.GetValue() else "classic")
        st.auto_update = self.autoupd.GetValue()
        st.extra_hard_sites_text = self.sites.GetValue()
        st.voice_on = self.voice_on.GetValue()
        st.voice_replies = self.voice_replies.GetValue()
        st.wake_phrases_text = self.wake.GetValue()
        st.reply_language = self.lang.GetStringSelection() or "hinglish"
        st.voice_model = self.voice_model.GetValue()
        st.tts_model = self.tts_model.GetValue()
        st.tts_voice = self.tts_voice.GetValue()
        st.checkpoint_steps = self.checkpoint.GetValue()
        st.user_stop = self.user_stop.GetValue()
        st.follow_up_s = self.follow_up.GetValue()
        st.voice_engine = "live" if self.engine.GetSelection() == 0 else "classic"
        st.live_model = self.live_model.GetValue()
        st.live_barge_in = self.barge_in.GetValue()
        old_theme, st.theme = st.theme, ["auto", "light", "dark"][self.theme.GetSelection()]
        if st.theme != old_theme:
            wx.CallAfter(self.app.frame.apply_theme)
        st.speed = "fast" if self.speed.GetSelection() == 1 else "default"
        st.custom_instructions = self.custom.GetValue()
        set_autostart(self.autostart.GetValue())
        self.app.apply_on_top()
        self.app.voice.apply_settings(restart=True)
        e.Skip()


# ---------------------------------------------------------------------- start with Windows / shortcut

def is_autostart() -> bool:
    return AS.is_on()


def set_autostart(on: bool) -> None:
    AS.set_on(on, launch_command())


def make_desktop_shortcut() -> str:
    from . import shortcuts
    return "Shortcut added to your desktop." if shortcuts.desktop(launch_command()) else "Could not make the shortcut."


# ---------------------------------------------------------------------- app

class WindowsSystem:
    """instant.System on the real laptop."""

    def __init__(self, device, arranger: WindowArranger):
        self.device, self.arranger = device, arranger

    def media_key(self, key: str, times: int = 1) -> bool:
        ok = True
        for _ in range(max(1, times)):
            ok = W.press_combo(key) and ok
        return ok

    def set_brightness(self, level: int) -> bool:
        cmd = ("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop)"
               f".WmiSetBrightness(1,{int(level)})")
        try:
            r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                               capture_output=True, timeout=15, creationflags=0x08000000)
            return r.returncode == 0
        except Exception:
            return False

    def lock(self) -> bool:
        return W.lock_pc()

    def scroll(self, direction: str) -> bool:
        hwnd = self.device._pick_target()
        if not hwnd:
            return False
        l, t, r, b = W.rect(hwnd)
        W.force_foreground(hwnd)
        return W.wheel((l + r) // 2, (t + b) // 2, direction, 5)

    def find_app(self, name: str):
        return self.device.find_app(name)

    def launch(self, app) -> bool:
        return self.device.launch(app)

    def open_url(self, url: str) -> bool:
        return self.device.open_url(url)

    def top_windows(self, n: int) -> list[int]:
        return [w[0] for w in self.arranger.b.windows()][:n]

    def keys(self, combo: str, focus_target: bool) -> bool:
        if focus_target:
            hwnd = self.device._pick_target()
            if hwnd:
                W.force_foreground(hwnd)
        return W.press_combo(combo)

    def open_uri(self, uri: str) -> bool:
        if not uri.startswith("ms-settings:"):
            return False
        try:
            os.startfile(uri)  # type: ignore[attr-defined]
            return True
        except OSError:
            return False

    def battery(self):
        return W.battery()

    def open_new_window(self, url: str) -> bool:
        from . import apps
        return apps.open_new_window(url)

    def window_screenshot(self) -> str | None:
        """Saves the front window (not a password/banking one) as a PNG in Pictures\\Friday."""
        import datetime as _dt
        from . import safety
        from PIL import ImageGrab
        wins = [w for w in self.arranger.b.windows() if not safety.is_hard_process(w[2])
                and not safety.HARD_TITLE_WORDS.search(w[1] or "")]
        if not wins:
            return None
        l, t, r, b = W.rect(wins[0][0])
        if r - l < 10 or b - t < 10:
            return None
        folder = Path(os.path.expanduser("~")) / "Pictures" / APP_NAME
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"window-{_dt.datetime.now():%Y%m%d-%H%M%S}.png"
        ImageGrab.grab(bbox=(l, t, r, b), all_screens=True).save(path)
        return str(path)

    def clear_drawing(self) -> None:
        wx.CallAfter(wx.GetApp().overlay.clear)

    def open_file(self, path: str) -> bool:
        try:
            os.startfile(path)  # type: ignore[attr-defined]
            return True
        except OSError:
            return False


class OverlayProxy:
    """The agent thread's handle on the drawing window: every call runs on the GUI thread."""

    def __init__(self, app: "AgentApp"):
        self.app = app

    def show(self, shapes) -> None:
        wx.CallAfter(self.app.overlay.show, shapes)

    def clear(self) -> None:
        if self.app.overlay.shapes:
            wx.CallAfter(self.app.overlay.clear)


class AgentApp(wx.App, App09, App100):
    def OnInit(self):
        from .uia import WindowsDevice  # Windows only
        self.settings = Settings()
        if self.settings.safe_drawing:  # 0.7.2: the window drew black on his GPU: draw without it
            os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--disable-gpu --disable-gpu-compositing")
        self.revived = 0  # times the type bar's page stopped answering and was made again
        self.shots_dir = os.environ.get("WINDOWSAGENT_SHOTS", "")
        if self.shots_dir:  # CI screenshots: let the screen grab see our windows
            W.exclude_from_capture = lambda h: False
        self.dark = UT.palette(self.settings.theme, UT.system_prefers_dark())["dark"]
        if self.dark:
            try:
                self.MSWEnableDarkMode()  # wx 3.3: dark native controls and menus
            except Exception:  # noqa: BLE001 - older wx
                pass
        self.gate = G.UserGate(on_wait=lambda k, m, s: wx.CallAfter(self._on_wait, k, m, s),
                               on_done=lambda: wx.CallAfter(self._on_wait_done))
        self.device = WindowsDevice()
        folder = app_dir()
        self.memory = MemoryStore(folder)
        self.history = HI.HistoryStore(folder)
        self.hist_id = None  # the History item of the running task
        self.recent = []  # last error / system lines of this run, for the check-up (0.7.2)
        from .launcher_win import Catalog
        self.catalog = Catalog()  # 0.8: apps / settings / commands for the Flow-style bar
        self.catalog.refresh()
        self.picks = LN.Picks(folder / "picks.json")
        self.rows: dict = {}  # id -> Item of the rows the bar shows now
        self.bar_query = ""
        self.last_task = ""
        self.last_report = ""
        self.previous_run = getattr(self, "previous_run", "") or _PREVIOUS_RUN
        self.glow = None
        self.reminder_store = ReminderStore(folder)
        self.skills = SkillLibrary(folder / "skills")
        self.arranger = WindowArranger(W.LayoutBackend())
        self.gauth = GoogleAuth(self.settings)
        self.calendar = CalendarClient(self.gauth)
        self.watcher = InterruptWatcher(W.esc_down, W.cursor)
        W.on_own_input = self.watcher.note_own_input
        self.watcher.start()
        self.mcp = McpHub(folder / "mcp.json", log=lambda k, t: wx.CallAfter(self.log, k, t))
        self.overlay = OverlayWindow()
        self.live_player = L.Player()
        self.last_spoken = False
        self.settings_win = None
        self.loop = AgentLoop(self.settings, self.device, self.gate,
                              log=lambda k, t: wx.CallAfter(self.log, k, t),
                              status=lambda s: wx.CallAfter(self._status, s),
                              arranger=self.arranger, memory=self.memory, reminder_store=self.reminder_store,
                              skills=self.skills, interrupt=self.watcher, calendar=self.calendar,
                              mcp=self.mcp, overlay=OverlayProxy(self), system=SA.Elevated(folder / "elevated"))
        self.loop.own_dirs = (str(folder), str(updater.app_root()))
        self.loop.on_admin = lambda what, badge: wx.CallAfter(self._admin_note, what, badge)
        self.instant = I.InstantRunner(WindowsSystem(self.device, self.arranger), self.arranger, self.memory,
                                       self.reminder_store, calendar=self.calendar,
                                       confirm=lambda q: self.gate.confirm(q) == G.ALLOW)
        self.gemini_voice = V.GeminiVoice(lambda: self.settings.api_key("gemini"), lambda: self.settings.voice_model,
                                          lambda: self.settings.tts_model, lambda: self.settings.tts_voice)
        self.speaker = V.Speaker(self.gemini_voice, lambda: self.settings.voice_replies,
                                 log=lambda t: wx.CallAfter(self.note_recent, "system", t))  # 0.7.2: notes, not popups
        self.voice = V.VoiceController(self.settings, self.gemini_voice, self.speaker,
                                       on_text=lambda t: wx.CallAfter(self.submit, t, True),
                                       on_stop=lambda: wx.CallAfter(self.stop, "Stopped by voice"),
                                       status=lambda t: wx.CallAfter(self._voice_status, t),
                                       log=lambda k, t: wx.CallAfter(self.log, k, t),
                                       busy=lambda: self.loop.running, make_live=self._make_live)
        self.reminder_service = ReminderService(self.reminder_store, lambda item: wx.CallAfter(self._remind, item))
        self.loop.on_finished = lambda summary, ok: wx.CallAfter(self._finished, summary, ok)
        self.loop.on_error = lambda where, text: D.record_error(app_dir(), where, text)
        self.loop.on_timing = self._save_timing  # 0.10
        self.voice.on_wake = self.prefetch_screen

        # windows: the glass WebView UI, or the old wx windows if WebView2 isn't there
        self.web = False
        if os.environ.get("ROVY_CLASSIC") != "1" and self.settings._get("ui", "web") != "classic":
            try:
                from . import gui_web
                if gui_web.available():
                    self.frame = gui_web.Host(self)
                    self.pill = gui_web.PillFrame(self)
                    self.web = True
            except Exception:  # noqa: BLE001 - any WebView2 trouble: the old windows still work
                (app_dir() / "webui-error.log").write_text(traceback.format_exc(), "utf-8")
                self.web = False
        if not self.web:
            self.frame = ChatFrame(self)
            self.pill = StatusPill()
            self.frame.RegisterHotKey(HK_SHOW, wx.MOD_CONTROL | wx.MOD_ALT, wx.WXK_SPACE)
            self.frame.RegisterHotKey(HK_STOP, wx.MOD_CONTROL | wx.MOD_ALT, ord("Q"))
            self.frame.RegisterHotKey(HK_TALK, wx.MOD_CONTROL | wx.MOD_ALT, ord("J"))
        else:
            # 0.7.0: Alt+Space = type bar (takes it over from Windows' window menu), no push-to-talk:
            # voice starts only from the wake word
            self.frame.Bind(wx.EVT_HOTKEY, lambda e: self.open_bar(from_hotkey=True), id=HK_BAR)
            self.frame.Bind(wx.EVT_HOTKEY, lambda e: self.open_bar(from_hotkey=True), id=HK_SHOW)
            self.frame.Bind(wx.EVT_HOTKEY, lambda e: self.stop("Stopped with Ctrl+Alt+Q"), id=HK_STOP)
            self.alt_space = self.frame.RegisterHotKey(HK_BAR, wx.MOD_ALT, wx.WXK_SPACE)
            self.frame.RegisterHotKey(HK_SHOW, wx.MOD_CONTROL | wx.MOD_ALT, wx.WXK_SPACE)
            self.frame.RegisterHotKey(HK_STOP, wx.MOD_CONTROL | wx.MOD_ALT, ord("Q"))
            from .edgeglow import EdgeGlow
            self.glow = EdgeGlow(lambda: self.settings.edge_glow, capture_ok=bool(self.shots_dir))
        self.device.before_input = self.pill.avoid
        self.tray = None
        try:
            from .gui_web import Tray
            self.tray = Tray(self)
        except Exception:  # noqa: BLE001 - no tray: closing the window still keeps Friday running
            self.tray = None
        self.init09()  # before any window opens or anything logs (0.9 restart test)
        self.init100()  # 1.0: lessons, known topics, phone approvals, meeting brief, voice typing
        self.instant.weather = self.weather_reply  # 0.9: "aaj ka mausam" answers right here
        self.instant.brief = self.brief_text
        self.fg_timer = wx.Timer()
        self.fg_timer.Bind(wx.EVT_TIMER, lambda e: self._tick())
        self.fg_timer.Start(400)
        self._glass_now = self.glass_on()
        self.look_timer = wx.Timer()  # charger out / Transparency effects off: switch to solid
        self.look_timer.Bind(wx.EVT_TIMER, lambda e: self._check_look())
        self.look_timer.Start(30_000)
        self.from_hotkey = False
        if self.web and not self.settings.onboarded and not self.shots_dir:
            self.open_settings("welcome")  # first start (or first start of 0.7.0): ask, don't assume
        elif "--background" not in sys.argv and not self.shots_dir:
            if self.web:
                if self.settings.home_view:
                    wx.CallAfter(self.show_chat)  # 0.9: the calm blue Home
                else:
                    self.open_settings("history")
            else:
                self.frame.Show()
                W.exclude_from_capture(self.frame.GetHandle())
        elif not self.web and self.shots_dir:
            self.frame.Show()
        self._welcome()
        self._after_update()
        if self.previous_run and self.tray and not self.shots_dir:
            self.note_recent("error", self.previous_run)
            self.tray.notify(APP_NAME, "Friday band ho gaya tha pichli baar. Wajah dekhne ke liye: tray > Diagnose.")
        threading.Thread(target=self._ensure_start_menu, name="shortcut", daemon=True).start()
        if self.shots_dir:
            wx.CallLater(4000, self._take_shots)
        self.voice.apply_settings()
        self.reminder_service.start()
        if self.settings.auto_update and not self.shots_dir:
            wx.CallLater(4000, self.check_updates)
            self.update_timer = wx.Timer()
            self.update_timer.Bind(wx.EVT_TIMER, lambda e: self.check_updates())
            self.update_timer.Start(6 * 3600 * 1000)
        return True

    # --- small helpers used by both UIs
    def log(self, kind: str, text: str):
        self.frame.add(kind, text)

    def _tick(self):
        self.device.note_foreground(W.foreground())
        if self.web:
            self._watch_pill()
            self._speaking_face()
            self.tick09()
        req = app_dir() / OPEN_REQUEST
        if req.exists():  # Friday started again from the Start menu while already running
            try:
                req.unlink()
            except OSError:
                pass
            self.show_chat()

    # --- 0.7.2: a type bar that stopped drawing is made again; the blob talks while Friday speaks
    def _watch_pill(self):
        import time as _t
        p = self.pill
        try:
            shown = p.IsShown()
        except RuntimeError:
            return
        now = _t.monotonic()
        stalled = now - getattr(self, "_last_watch", now) > 2  # our own thread was busy: not the page's fault
        self._last_watch = now
        if not shown or not p.ready or stalled or not hasattr(p, "last_pong"):
            p.last_pong = now
            return
        if now - getattr(p, "last_ping", 0) > 3:
            p.last_ping = now
            p.post({"type": "ping"})
        if now - p.last_pong > 10:
            self.revive_pill()

    def revive_pill(self):
        from . import gui_web
        old = self.pill
        self.revived += 1
        D.record_error(app_dir(), "Type bar stopped drawing", f"The page in Friday's bar stopped answering (time {self.revived}); made it again.")
        self.note_recent("error", "The type bar stopped drawing; Friday made it again.")
        new = gui_web.PillFrame(self)
        for k in ("at_top", "steps", "mode", "wait", "text", "title", "bar", "answer", "error"):
            setattr(new, k, getattr(old, k))
        self.pill = new
        self.device.before_input = new.avoid
        try:
            old.Destroy()
        except RuntimeError:
            pass
        if new.bar:
            new.open_bar()
        elif new.wait or self.loop.running:
            new._push()
        else:
            self.glow_for(new)
        if self.revived >= 2 and not self.settings.safe_drawing:
            self.settings.safe_drawing = True
            if self.tray:
                self.tray.notify(APP_NAME, "Friday ka window theek se draw nahi ho raha tha. Safe drawing on kar diya: "
                                           "Friday restart karo (tray > Quit, phir Start menu).")

    def _speaking_face(self):
        """While Friday reads a reply aloud the pill shows the blob talking (mouth opens and closes)."""
        p = self.pill
        talking = self.speaker.speaking.is_set()
        if talking and p.mode != "speaking" and not p.wait and not self.loop.running and \
                not self.voice.listening.is_set():
            p._spoke = True
            p.mode = "speaking"
            p._cancel_hide()
            p._push()
        elif not talking and getattr(p, "_spoke", False) and p.mode == "speaking":
            p._spoke = False
            p.mode = "done"
            p._push()
            p._cancel_hide()
            if not p.bar:
                p._hide_call = wx.CallLater(4000, lambda: p.finish() if p and p.idle() and not p.bar else None)

    # --- 0.7.0 glass UI: no chat panel, messages go to the bar / pill / Settings / History
    def note_recent(self, kind: str, text: str):
        if kind in ("error", "system"):
            import datetime as _dt
            self.recent = (self.recent + [f"{_dt.datetime.now():%H:%M:%S} {kind}: {text}"])[-12:]

    def on_message(self, kind: str, text: str):
        """Host.add() lands here (web UI only)."""
        self.note_recent(kind, text)
        if kind != "user":
            self.home_line(kind, text)
        if kind == "action":
            self.pill_step(text)
        elif kind == "agent":
            self.pill.show_answer(text)
        elif kind == "error":
            if self.user_turn():
                self.pill.show_answer(text, error=True)
            elif self.tray:  # 0.7.2: a background error (MCP, wake word) never pops Friday open
                self.tray.set_tip("Kuch dikkat hai: tray > Diagnose")
        elif kind == "system":
            if self.settings_win:
                try:
                    self.settings_win.toast(text)
                    return
                except RuntimeError:
                    self.settings_win = None
            if self.pill.bar and not self.loop.running and not self.pill.answer:
                self.pill.show_answer(text)  # never over the answer he is reading

    def user_turn(self) -> bool:
        """Is he using Friday right now (a task, the bar, a voice turn)? Only then may Friday show itself."""
        p = self.pill
        try:
            shown = p.IsShown()
        except RuntimeError:
            shown = False
        return bool(self.loop.running or p.bar or p.wait or (shown and not getattr(p, "dismissed", False))
                    or self.voice.listening.is_set())

    def say_ui(self, text: str):
        """A short reply to him wherever he's looking (bar / pill, or the chat in the old UI)."""
        if self.web:
            self.pill.show_answer(text)
        else:
            self.frame.add("system", text)

    def glow_for(self, pill):
        if not self.glow:
            return
        if not pill.IsShown():
            self.glow.set("off")
        elif pill.mode == "waiting" or pill.wait:
            self.glow.set("waiting")
        elif pill.mode in ("listening", "speaking"):
            self.glow.set("listening")
        elif pill.mode in ("working", "thinking") or pill.bar:
            self.glow.set("active")
        else:
            self.glow.set("off")

    def open_bar(self, from_hotkey: bool = False):
        if not self.web:
            self.show_chat(from_hotkey)
            return
        # opened from another app: "this"/"here" in the next task means that app
        self.from_hotkey = from_hotkey and W.root(W.foreground()) not in (W.root(self.pill.GetHandle()),)
        self.prefetch_screen()
        self.pill.open_bar()
        if self.mcp.path.exists() and not self.mcp.started:
            self.start_mcp()

    # --- first start (0.7.0): language, microphone, screen access, each asked
    def welcome_state(self, step: int) -> dict:
        from . import perms
        return perms.welcome_state(self.settings, step, perms.mic_state())

    def welcome_action(self, a: str, m: dict, win):
        from . import perms
        st, step = self.settings, int(m.get("step") or 1)
        if a == "welcome_lang":
            v = str(m.get("v"))
            if v in ("hinglish", "english", "hindi", "auto"):
                st.reply_language = v
        elif a == "welcome_mic_open":
            perms.open_mic_settings()
        elif a == "welcome_mic_skip":
            st.voice_on = False
            self.voice.apply_settings(restart=True)
            step = 3
        elif a == "welcome_mic_yes":
            st.voice_on = True
            self.voice.apply_settings(restart=True)
            step = 3
        elif a == "welcome_screen":
            perms.apply_screen(st, str(m.get("v")))
        elif a == "welcome_step":
            step = int(m.get("to") or step)
        elif a in ("welcome_done", "welcome_skip"):
            st.onboarded = True
            win.show_settings("history")
            return None
        return self.welcome_state(step)

    def history_rows(self) -> list[dict]:
        import datetime as _dt
        return HI.rows(self.history, _dt.datetime.now())

    def _history_changed(self):
        if self.settings_win:
            try:
                self.settings_win.refresh_history()
            except (RuntimeError, AttributeError):
                pass

    def _admin_note(self, what: str, badge: str):
        self.history.add(what.splitlines()[0], "admin", "", badge)
        self._history_changed()

    def glass_on(self) -> bool:
        if self.web and self.shots_dir and os.environ.get("ROVY_FORCE_GLASS") == "1":
            return True  # CI screenshots: the CI desktop reports transparency off
        return self.web and GL.want_glass(self.settings.ui_style, self.settings.fast_on_battery,
                                          safe_drawing=self.settings.safe_drawing)

    def look(self) -> dict:
        self.dark = UT.palette(self.settings.theme, UT.system_prefers_dark())["dark"]
        return WU.look(self.settings, self.dark, self.glass_on())

    def refresh_look(self):
        for w in (self.frame, self.pill, self.settings_win):
            if w:
                try:
                    w.apply_theme() if hasattr(w, "apply_theme") else None
                except RuntimeError:  # window already gone
                    pass

    def _check_look(self):
        now = self.glass_on()
        if now != self._glass_now:
            self._glass_now = now
            self.refresh_look()

    def pill_step(self, text: str):
        if self.loop.running:
            self.pill.step(text)
            if self.glow:
                self.glow_for(self.pill)

    def _ensure_start_menu(self):
        if getattr(sys, "frozen", False):
            return
        from . import shortcuts
        try:
            AS.migrate(launch_command())
            updater.sync_installed_version(VERSION)  # installed with the installer/winget: keep its version right
            msg = shortcuts.ensure_start_menu(launch_command(), self.settings)
        except Exception:  # noqa: BLE001 - never block start-up on a shortcut
            return
        if msg:
            wx.CallAfter(self.log, "system", msg)

    def _after_update(self):
        """After a self-update: tell the user once (tray balloon + menu line), then forget it."""
        last = self.settings._get("last_update", None)
        if not isinstance(last, dict):
            return
        if last.get("to") == VERSION:
            note = f"✓ Update ho gaya: {APP_NAME} {last.get('from', '?')} se {VERSION}"
            if self.tray:
                self.tray.update_note = note

                def quiet_then_notify():  # 0.9: no balloon during a test on his calendar or a full-screen app
                    try:
                        busy = self.update_quiet_reason()
                    except Exception:  # noqa: BLE001
                        busy = ""
                    if not busy:
                        wx.CallAfter(self.tray.notify, APP_NAME, note)
                wx.CallLater(3000, lambda: threading.Thread(target=quiet_then_notify, daemon=True).start())
            self.log("system", note)
        self.settings._set("last_update", None)

    def _take_shots(self):  # pragma: no cover - CI only
        if self.web:
            return self._take_shots_web()
        return self._take_shots_classic()

    def _take_shots_web(self):  # pragma: no cover - CI only
        """0.7.0 CI screenshots of the real windows + a real Alt+Space keystroke test:
        1 type bar with answer + edge glow, 2 admin Allow card (amber glow), 3 "hi rovy" pill,
        4 main window (Settings > History)."""
        from PIL import ImageGrab
        out = Path(self.shots_dir)
        out.mkdir(parents=True, exist_ok=True)
        info = {"alt_space_registered": bool(getattr(self, "alt_space", False))}
        p = self.pill

        def screen(name):
            wx.SafeYield()
            ImageGrab.grab(all_screens=True, include_layered_windows=True).save(out / name)

        def step(i=0):
            """0.9: a failing step prints its traceback and ends the run (no silent 8-minute timeout);
            if the app stops responding for 60 s, every thread's stack is printed and the run ends."""
            import faulthandler
            print(f"SHOT STEP {i}", flush=True)
            try:
                faulthandler.dump_traceback_later(60, exit=True, file=sys.__stdout__)
            except Exception:  # noqa: BLE001
                pass
            try:
                step_body(i)
            except Exception:  # noqa: BLE001
                err = traceback.format_exc()
                print(f"SHOT STEP {i} FAILED\n{err}", flush=True)
                info.setdefault("errors", []).append(f"step {i}: {err.strip().splitlines()[-1]}")
                print("SHOTS_INFO", json.dumps(info, default=str), flush=True)
                import faulthandler
                faulthandler.cancel_dump_traceback_later()
                self.quit()

        def step_body(i=0):
            if i == 0:
                # real keys: Alt+Space -> hotkey -> bar; then typing goes into the page; Enter -> instant reply
                W.press_combo("alt+space")
                wx.CallLater(1500, step, 1)
            elif i == 15:  # second try of the typing test
                self.pill.close_bar()
                W.press_combo("alt+space")
                wx.CallLater(1500, step, 1)
            elif i == 1:
                info["bar_open_after_alt_space"] = bool(p.IsShown() and p.bar)
                info["bar_focused"] = W.root(W.foreground()) == W.root(p.GetHandle())
                try:
                    W.type_unicode("time kya hai")
                    W.press_combo("enter")
                except Exception as ex:  # noqa: BLE001
                    info["typed_error"] = repr(ex)
                wx.CallLater(2500, step, 2)
            elif i == 2:
                rows = self.history_rows()
                info["typed_ok"] = bool(rows and rows[0]["text"] == "time kya hai")
                if not info["typed_ok"] and not info.get("retried"):
                    info["retried"] = True
                    info["first_try_answer"] = p.answer[:80]
                    wx.CallLater(500, step, 15)
                    return
                info["reply"] = (rows[0]["reply"] if rows else "")[:80]
                info["answer_shown"] = p.answer[:80]
                info["glow"] = self.glow.state if self.glow else None
                # the mockup's scene: steps + a file list under the bar
                p.bar, p.text, p.mode = True, "downloads mein 1 mahine se purani zip files dikhao", "done"
                p.steps = ["Downloads folder padha (412 files)", "30 din se purani .zip chuni"]
                p.show_answer("6 zip files mili, total 1.8 GB:\n- Friday-0.4.0-portable.zip | 48 MB · 2 Nov\n"
                              "- dataset-ptbxl.zip | 1.2 GB · 14 Oct\n- slides-week3.zip | 22 MB · 9 Oct\n"
                              "Delete karna ho toh bolo: pehle poochunga, phir Windows ka admin prompt aayega.")
                p._push(set_input=True)
                wx.CallLater(2500, step, 3)
            elif i == 3:
                screen("1-typebar.png")
                info["glow_typebar"] = self.glow.state if self.glow else None
                p.steps = []
                p.answer = ""
                p.text = "wo 6 zip files delete kar do"
                p.show_wait("admin", "Ye 6 cheezein Recycle Bin mein bhejun? (1.8 GB)\n"
                            "C:\\Users\\dev\\Downloads\\Friday-0.4.0-portable.zip\n"
                            "C:\\Users\\dev\\Downloads\\dataset-ptbxl.zip\n… +4 aur\nTask: wo 6 zip files delete kar do", False)
                p._push(set_input=True)
                wx.CallLater(2500, step, 4)
            elif i == 4:
                screen("2-allow-admin.png")
                info["glow_admin"] = self.glow.state if self.glow else None
                p.finish()
                p.voice("Sun raha hoon…")
                p.transcript("kal subah 7 baje ka reminder laga do")
                wx.CallLater(2500, step, 5)
            elif i == 5:
                screen("3-wakeword.png")
                info["glow_voice"] = self.glow.state if self.glow else None
                p.finish()
                self.history.add("6 zip files Recycle Bin mein bheji", "admin", "", "Allowed")
                info["onboarded_before"] = self.settings.onboarded
                self.open_settings("history")  # not onboarded yet: the first-start steps come first
                wx.CallLater(3500, step, 51)
            elif i == 51:
                w = self.settings_win
                w.post({"type": "welcome", "welcome": self.welcome_state(3)})
                wx.CallLater(1200, step, 52)
            elif i == 52:
                screen("4-first-start.png")
                info["mic_state"] = self.welcome_state(2)["mic"]
                self.welcome_action("welcome_done", {}, self.settings_win)
                wx.CallLater(2500, step, 6)
            elif i == 6:
                screen("5-settings-history.png")
                info["onboarded_after"] = self.settings.onboarded
                info["glow_after"] = self.glow.state if self.glow else None
                info["web"] = self.web
                info["tray"] = bool(self.tray and self.tray.IsIconInstalled())
                info["version"] = VERSION
                info["app_dir"] = str(app_dir())
                info["wake"] = self.settings.wake_phrases_text
                info["voice_on"] = self.settings.voice_on
                info["history_rows"] = len(self.history_rows())
                self.open_diagnostics()  # 0.7.2: the check-up runs for real on the runner (no key there)
                wx.CallLater(15000, step, 7)
            elif i == 7:
                screen("6-diagnostics.png")
                info["diag_report"] = self.last_report[:3000]
                sp = self.pill
                sp.answer, sp.error = "Aaj 3 naye mail: Dr. Sharma (project review kal 11 baje), GATE admit card, Amazon order.", False
                sp.mode, sp.title, sp.text = "speaking", "Friday · bol raha hoon", ""
                sp._push()
                wx.CallLater(2500, step, 8)
            elif i == 8:
                screen("7-speaking.png")
                info["pill_size_speaking"] = list(self.pill.GetSize())
                info["pill_compact"] = self.pill.compact()
                self.pill.finish()
                self.catalog.refresh(force=True)
                wx.CallLater(3000, step, 9)
            elif i == 9:  # 0.8: real Alt+Space, real typing, rows from the real Start menu
                W.press_combo("alt+space")
                wx.CallLater(1200, step, 10)
            elif i == 10:
                try:
                    W.type_unicode("note")
                except Exception as ex:  # noqa: BLE001
                    info["rows_typed_error"] = repr(ex)
                wx.CallLater(2500, step, 11)
            elif i == 11:
                screen("8-flow-rows.png")
                info["catalog_size"] = len(self.catalog.all())
                info["rows_note"] = [r.title for r in self.rows.values()]
                info["bar_size_rows"] = list(self.pill.GetSize())
                self.settings.theme = "light"
                self.refresh_look()
                wx.CallLater(1500, step, 12)
            elif i == 12:
                screen("9-flow-light.png")
                info["calc"] = LN.calc("18*24+150")
                self.pill.close_bar()
                self.settings.theme = "dark"
                self.refresh_look()
                if self.settings_win:
                    self.settings_win.Destroy()
                # 0.9: a plain question goes the no-screen way (no keys on the runner: every model says so)
                self.submit("what is the capital of australia?")
                info["plain_routed"] = self.asking
                wx.CallLater(6000, step, 113)
            elif i == 113:
                info["plain_reply"] = (self.pill.answer or "")[:160]
                info["plain_loop_ran"] = self.loop.running
                self.pill.finish()
                self.open_home()  # the calm blue Home, as the tray click opens it
                wx.CallLater(2500, step, 114)
            elif i == 114:
                h = self.home_win
                h.post({"type": "home", "home": {"lines": [
                    ["user", "mera latest mail check karo"],
                    ["agent", "3 naye mail: Dr. Sharma (project review kal 11 baje), GATE admit card, Amazon order."],
                    ["user", "aaj ka mausam"],
                    ["agent", "Jaipur mein abhi 14°C (saaf aasmaan), mehsoos 13°C. Aaj 24° / 9°."]],
                    "mode": "listening", "weather": "Jaipur 14°C · saaf aasmaan"}})
                wx.CallLater(3500, step, 115)
            elif i == 115:
                screen("10-home.png")
                info["home_size"] = list(self.home_win.GetSize())
                info["home_sys"] = self._sys
                self.settings.theme = "light"
                self.refresh_look()
                self.home_win.apply_theme()
                wx.CallLater(2000, step, 116)
            elif i == 116:
                screen("11-home-light.png")
                self.settings.theme = "dark"
                self.refresh_look()
                self.home_win.Destroy()
                self.home_win = None
                self.settings.mini_orb = True
                self.pill.task("downloads mein purani zip files dhundo")
                self.pill.text = "Downloads folder padh raha hoon…"
                self.pill.mode = "working"
                self.pill._push()
                self._orb("working")
                wx.CallLater(2500, step, 117)
            elif i == 117:
                info["orb_shown"] = bool(self.orb_win and self.orb_win.IsShown())
                if self.cursor is not None:
                    sw, sh = wx.GetDisplaySize()
                    self.cursor.point(sw // 3, sh // 2, "click")
                wx.CallLater(1200, step, 118)
            elif i == 118:
                screen("12-orb-cursor.png")
                info["cursor_visible"] = bool(self.cursor and self.cursor.visible)
                self.pill.finish()
                self.settings.mini_orb = False
                self._orb("ready")
                self.settings.app_notes = ("Excel: dates are DD-MM-YYYY\nChrome: open links in a new tab\n"
                                           "WhatsApp: never send without asking me")
                self.open_settings("telegram")
                wx.CallLater(3000, step, 119)
            elif i == 119:
                screen("13-settings-telegram.png")
                self.settings_win.go("voice")
                wx.CallLater(1500, step, 120)
            elif i == 120:
                screen("14-settings-voiceid.png")
                self.settings_win.go("apps")
                wx.CallLater(1500, step, 121)
            elif i == 121:
                screen("15-settings-apps.png")
                info["guide_routed"] = GM.is_guide_ask("settings mein bluetooth kahan hai")
                info["act_mode"] = self.settings.act_mode
                print("SHOTS_INFO", json.dumps(info, default=str), flush=True)
                import faulthandler
                faulthandler.cancel_dump_traceback_later()
                self.quit()
        step()

    def _take_shots_classic(self):  # pragma: no cover - CI only
        """CI screenshots of the real windows: pill listening, task card with Allow, chat panel, settings."""
        from PIL import ImageGrab
        out = Path(self.shots_dir)
        out.mkdir(parents=True, exist_ok=True)
        demo = [("user", "aaj ka schedule batao"),
                ("agent", "Aaj 3 cheezein hain, pehli 10 baje:\n10:00 AM  Project review\n2:30 PM  DSA practice\n6:00 PM  Gym"),
                ("user", "chrome aur notepad side by side kar do"),
                ("agent", "⚡ Ho gaya, Chrome left aur Notepad right mein hai."),
                ("action", "Snap left/right: 2 windows"),
                ("system", "🎙 Live voice: jawab 0.9 sec mein shuru hua")]
        info = {}

        def grab(win, name, pad=0):
            win.Raise()
            wx.SafeYield()
            r = win.GetScreenRect()
            ImageGrab.grab(bbox=(r.x - pad, r.y - pad, r.x + r.width + pad, r.y + r.height + pad),
                           all_screens=True).save(out / name)

        def screen(name):
            wx.SafeYield()
            ImageGrab.grab(all_screens=True).save(out / name)

        f, p = self.frame, self.pill

        def step(i=0):
            if i == 0:
                for k, t in demo:
                    f.add(k, t)
                f.set_state("listening")
                p.voice("Sun raha hoon…")
                p.transcript("kal shaam 6 baje gym add kar do calendar mein")
                wx.CallLater(2500, step, 1)
            elif i == 1:
                screen("1-pill-listening.png")
                p.task("kal shaam 6 baje gym add kar do calendar mein")
                p.step("Google Calendar dekha")
                p.step("Kal 6:00 - 7:00 PM khaali hai")
                p.show_wait("confirm", "Calendar mein add karun: Gym, kal 6:00 - 7:00 PM?", False)
                f.show_wait("confirm", "Calendar mein add karun: Gym, kal 6:00 - 7:00 PM?", False)
                wx.CallLater(2500, step, 2)
            elif i == 2:
                screen("2-pill-allow.png")
                p.finish()
                f.hide_wait()
                f.set_state("ready")
                wx.CallLater(1500, step, 3)
            elif i == 3:
                grab(f, "3-panel.png")
                # real keystrokes into the page: WebView -> JS -> Python -> instant command -> page
                self.show_chat()
                wx.CallLater(800, step, 31)
            elif i == 31:
                try:
                    sim = wx.UIActionSimulator()
                    for ch in "time kya hai":
                        sim.Char(ord(ch))
                    sim.Char(wx.WXK_RETURN)
                except Exception as ex:  # noqa: BLE001 - CI only; keep going to the settings shot
                    info["typed_error"] = repr(ex)
                wx.CallLater(2500, step, 32)
            elif i == 32:
                info["typed_ok"] = ("user", "time kya hai") in getattr(f, "messages", [])
                info["reply"] = next((t for k, t in reversed(getattr(f, "messages", [])) if k == "agent"), "")[:80]
                self.open_settings("look")
                wx.CallLater(3500, step, 4)
            elif i == 4:
                screen("4-settings-look.png")
                info["glass"] = getattr(f, "glass_info", {})
                info["web"] = self.web
                info["tray"] = bool(self.tray and self.tray.IsIconInstalled())
                info["version"] = VERSION
                info["app_dir"] = str(app_dir())
                info["wake"] = self.settings.wake_phrases_text
                print("SHOTS_INFO", json.dumps(info))
                self.quit()
        step()

    def _welcome(self):
        if self.web:
            if NEEDS_KEY[self.settings.provider] and not self.settings.api_key(self.settings.provider) and not self.shots_dir:
                self.open_settings("general")
                wx.CallLater(1500, lambda: self.settings_win and self.settings_win.toast(
                    f"Pehle {self.settings.provider_name} API key daalo, phir Save."))
            elif self.tray and self.settings.tray_tips < 1 and not self.shots_dir:
                self.settings.tray_tips = 1
                wx.CallLater(2500, self.tray.notify, f"{APP_NAME} {VERSION} ready",
                             "Alt+Space = type karo · \"friday\" = bolo · tray icon = Settings aur History")
            return
        f = self.frame
        f.add("system", f"{APP_NAME} {VERSION}. Bolo ya likho kya karna hai, jaise \"Chrome mein IRCTC train timings search karo\".")
        f.add("system", "Ctrl+Alt+Space = Friday kholo · Ctrl+Alt+J = bolo · Ctrl+Alt+Q ya Esc do baar = roko. "
                        "Window band karo toh Friday tray mein chalta rahega.")
        f.add("system", "Login, password, OTP aur payment hamesha tumhare: main rukta hoon, screen nahi padhta, Continue ka wait karta hoon.")
        if NEEDS_KEY[self.settings.provider] and not self.settings.api_key(self.settings.provider):
            f.add("error", f"Abhi {self.settings.provider_name} API key nahi hai. Settings (⚙) mein daalo.")

    # --- agent callbacks (on the GUI thread)
    def _status(self, s: str):
        warn = s.startswith("Your turn") or s.startswith("Waiting for your")
        self.frame.set_state("waiting" if warn else "working", "Tumhari baari" if warn else "Kaam chalu")
        if self.web:
            if not warn:
                self.pill.text = s
                self.pill.mode = "working"
                self.pill._push()
        else:
            self.pill.set_text((f"{APP_NAME} · " + s) + ("  (Ctrl+Alt+Q stops)" if not warn else ""), warn)
        if self.tray:
            self.tray.set_tip(s[:60])

    def _on_wait(self, kind, message, soft):
        self.remote_wait_note(kind, message)
        self.frame.show_wait(kind, message, soft)
        self.pill.show_wait(kind, message, soft)
        if self.web:
            if kind == "ask":
                self.pill.open_bar()  # he types the answer in the bar
                self.speaker.say(message)
            elif kind == "confirm":
                self.speaker.say("Allow karun? " + message.splitlines()[0])
            elif kind == "admin":
                self.speaker.say("Admin wala kaam hai. Screen pe dekh ke Allow dabao.")
            elif self.tray and kind == "handoff":
                self.tray.notify(f"{APP_NAME}: tumhari baari", message[:200])
            return
        if kind == "handoff":
            self.frame.add("system", "Tumhari baari: " + message)
            if not self.frame.IsShown():
                self.frame.ShowWithoutActivating()  # the app you log in to keeps the focus
                W.exclude_from_capture(self.frame.GetHandle())
        else:
            if not self.web:
                self.show_chat()
            if kind == "ask":
                self.show_chat()
                self.speaker.say(message)
            elif kind == "confirm":
                self.speaker.say("Allow karun? " + message.splitlines()[0])

    def _on_wait_done(self):
        self.frame.hide_wait()
        self.pill.wait_done()

    def stop_text(self, summary: str, ok: bool) -> str:
        """What the bar and History show when a task ends. 0.7.2: never a bare "Ruk gaya" any more,
        the reason Friday stopped is shown (it used to be hidden behind it)."""
        return WU.end_text(summary, ok, getattr(self.loop, "last_reason", ""))

    def _finished(self, summary, ok):
        self.reply_remote(self.stop_text(summary, ok))
        if summary:
            self.speaker.say(summary)
        elif not ok:  # 0.7.2: say why it stopped too (first sentence only)
            self.speaker.say(self.stop_text(summary, ok).split(". ")[0][:160])
        if self.hist_id is not None:
            self.history.update(self.hist_id, reply=self.stop_text(summary, ok))
            self.hist_id = None
            self._history_changed()
        if self.last_spoken:
            self.last_spoken = False
            self.voice.follow_up()
        self.frame.set_running(False)
        self.frame.hide_wait()
        if self.tray:
            self.tray.set_tip("Ready")
        if self.web:
            self.pill.wait = None
            self.pill.title = APP_NAME
            self.pill.show_answer(self.stop_text(summary, ok), error=not ok)
            return
        self.pill.finish()
        self.show_chat()

    # --- user actions
    def submit(self, text: str, spoken: bool = False):
        self.last_spoken = spoken
        if self.web:
            self.home_line("user", ("🎙 " if spoken else "") + text)
        if spoken:
            self.frame.add("system", "🎙 " + text)
        if self.gate.waiting == "ask":
            self.frame.add("user", text)
            self.gate.press(G.REPLY, text)
            return
        if self.gate.waiting == "confirm" and spoken:
            t = I.normalize(text)
            if t in ("haan", "han", "ha", "yes", "allow", "ok", "okay", "theek hai", "kar do", "haan karo"):
                self.answer(G.ALLOW)
                return
            if t in ("nahi", "nahin", "no", "deny", "mat karo", "rehne do"):
                self.answer(G.DENY)
                return
        if self.loop.running or self.asking:
            if I.normalize(text) in STOP_WORDS:
                self.stop("Stopped by you")
                return
            self.say_ui("Pichla kaam abhi chal raha hai. Pehle Stop dabao, ya wait karo.")
            return
        if D.is_diagnose_ask(text):
            self.from_hotkey = False
            self.open_diagnostics()
            return
        action = I.parse(text)
        if action is not None and action.kind == "smalltalk" and action.args.get("kind") == "ack" and spoken:
            action = None  # 1.0.1: a spoken "ok" may answer Friday's last question; let the AI read it
        if action is not None:
            from_hotkey = self.from_hotkey
            self.from_hotkey = False

            def work():
                try:
                    reply = self.instant.run(action)
                except Exception as ex:
                    reply = f"Ye nahi ho paaya ({type(ex).__name__})."
                wx.CallAfter(self._instant_done, text, reply, from_hotkey)
            threading.Thread(target=work, name="instant", daemon=True).start()
            return
        self._route(text)

    def _route(self, text: str):
        """0.9: a plain question (no app, file, mail or system) is answered without the screen,
        by NVIDIA first if he saved a key (his option B), else Gemini with Google Search.
        0.10: "how do I… / kaise karu…" about the screen or an app is guide mode: Friday draws, never acts."""
        if GM.is_guide_ask(text) and (self.settings.guide_auto or GM.strip_force(text) != text.strip()):
            self._start_loop(GM.strip_force(text) or text, guide=True)
            return
        if self.wants_plain(text):
            self.start_ask(text)
        else:
            self._start_loop(text)

    def _instant_done(self, text: str, reply: str | None, from_hotkey: bool):
        if reply is None:  # not something the fast path can do: let the AI loop handle it
            self.from_hotkey = from_hotkey
            self._route(text)
            return
        self.reply_remote(reply)
        self.memory.log_request(text)
        self.history.add(text, "voice" if self.last_spoken else "bar", reply)
        self._history_changed()
        self.frame.add("user", text)
        self.frame.add("agent", "⚡ " + reply)
        self.speaker.say(reply)
        if self.last_spoken:
            self.last_spoken = False
            self.voice.follow_up()

    def prefetch_screen(self):
        """0.10: start reading the front window as soon as the bar opens or the wake word is heard."""
        try:
            if self.settings.screen_read and not self.loop.running and hasattr(self.device, "prefetch"):
                self.device.prefetch()
        except Exception:  # noqa: BLE001 - only a speed-up
            pass

    def _save_timing(self, rec: dict):
        try:
            TM.append(app_dir() / "timings.jsonl", rec)
        except OSError:
            pass

    def timing_text(self) -> str:
        return TM.summary_text(TM.summary(TM.load(app_dir() / "timings.jsonl")))

    def _start_loop(self, text: str, guide: bool = False):
        if not self.settings.screen_read:  # he said "Not now" to screen access
            msg = ("Screen access is off, so I can't work inside apps. Turn it on in Settings > System access, "
                   "or ask for a quick command (volume, apps, files, Calendar).")
            self.history.add(text, "voice" if self.last_spoken else "bar", msg)
            self._history_changed()
            self.say_ui(msg)
            self.speaker.say(msg)
            return
        self.hist_id = self.history.add(text, "voice" if self.last_spoken else "bar", "…")
        self._history_changed()
        self.frame.set_running(True)
        self.pill.task(text)
        self.last_task = text
        D.mark_task(app_dir(), text)
        self.loop.start(text, from_current_window=self.from_hotkey, guide=guide)
        self.from_hotkey = False

    def _voice_status(self, t: str):
        if not self.loop.running:
            self.frame.set_state(UT.voice_state(t))
        self.pill.voice(t)
        if not (t.startswith("Sun raha") or t.startswith("Samajh raha") or t.startswith("Bol raha")):
            wx.CallLater(2500, self._hide_pill_if_idle)

    def _hide_pill_if_idle(self):
        if self.web and (self.pill.bar or self.pill.answer):
            return  # the type bar / a fresh answer has its own way out (Esc, click away, timer)
        if not self.loop.running and not self.voice.listening.is_set() and not self.gate.waiting:
            self.pill.finish()

    def _remind(self, item: dict):
        text = item.get("text") or "Reminder"
        late = " (thoda late, app band tha)" if item.get("missed") else ""
        self.frame.add("agent", f"⏰ Yaad dila raha hoon: {text}{late}")
        self.history.add(text, "reminder", "⏰ yaad dilaya" + late)
        self._history_changed()
        if self.tray:
            self.tray.notify(f"{APP_NAME} reminder", text)
        else:
            try:
                import wx.adv
                wx.adv.NotificationMessage(f"{APP_NAME} reminder", text).Show(timeout=15)
            except Exception:
                pass
        self.speaker.say(f"Yaad dila raha hoon: {text}")
        if not self.web and not self.frame.IsShown():
            self.frame.ShowWithoutActivating()

    def answer(self, a: str):
        self.gate.press(a)

    def stop(self, reason: str = "Stopped by you"):
        self.voice.stop_live()
        self.stop_ask()
        if self.loop.running:
            self.loop.stop(reason)

    def show_chat(self, from_hotkey: bool = False):
        if self.web:  # 0.9: the main window is the calm blue Home (Settings from its ⚙); 0.7.0: Settings
            if self.settings.home_view and self.settings.onboarded:
                self.open_home()
            else:
                self.open_settings("history")  # first start: the setup steps come first
            return
        # Opened with the hotkey from another app: "this"/"here" in the next task means that app.
        self.from_hotkey = from_hotkey and W.root(W.foreground()) != W.root(self.frame.GetHandle())
        self.frame.Show()
        self.frame.Raise()
        self.frame.Iconize(False)
        W.force_foreground(self.frame.GetHandle())
        W.exclude_from_capture(self.frame.GetHandle())
        if self.web:
            self.frame.apply_look()
        self.frame.focus_input()
        if self.mcp.path.exists() and not self.mcp.started:
            self.start_mcp()

    def hide_chat(self):
        if not self.web:
            self.frame.Hide()
        n = self.settings.tray_tips
        if self.tray and n < 3:
            self.settings.tray_tips = n + 1
            self.tray.notify(f"{APP_NAME} background mein chal raha hai",
                             "Alt+Space = type karo, \"friday\" = bolo, tray icon = Settings. Band karna ho toh tray > Quit.")

    def toggle_wake(self):
        self.settings.voice_on = not self.settings.voice_on
        self.voice.apply_settings(restart=True)
        self.log("system", "Wake word chalu hai." if self.settings.voice_on else "Wake word band kiya.")

    def toggle_autostart(self):
        on = not AS.is_on()
        ok = AS.set_on(on, launch_command())
        self.log("system", ("Ab Friday Windows ke saath (tray mein) start hoga." if on else "Windows ke saath start band.")
                 if ok else "Ye setting save nahi ho paayi.")

    # --- settings
    def open_settings(self, section: str = "general"):
        if not self.web:
            SettingsDialog(self.frame, self).ShowModal()
            return
        if self.settings_win:
            try:
                self.settings_win.Show()
                self.settings_win.Iconize(False)
                self.settings_win.Raise()
                self.settings_win.go(section)
                W.force_foreground(self.settings_win.GetHandle())
                return
            except RuntimeError:
                self.settings_win = None
        from .gui_web import SettingsFrame
        w = self.settings_win = SettingsFrame(self, section)
        w.Bind(wx.EVT_WINDOW_DESTROY, lambda e: (self._settings_gone(w) if e.GetWindow() is w else None, e.Skip()))
        w.Show()
        w.apply_look()
        W.force_foreground(w.GetHandle())

    def _settings_gone(self, w):
        if self.settings_win is w:
            self.settings_win = None
            if not self.shots_dir:
                self.hide_chat()  # first few times: "Friday tray mein chal raha hai"

    def cal_status(self) -> str:
        a = self.gauth
        if a.connected:
            return "Connected ✓"
        if a.client():
            return "Client file saved. Now press Connect and sign in."
        return "Not set up yet (see SETUP.md)."

    def settings_extra(self) -> dict:
        return {"tg_status": self.telegram_status(), "vid_status": self.voiceid_status(),
                "autostart": AS.is_on(), "cal_status": self.cal_status(), "mcp_status": self.mcp_summary(),
                "version": VERSION, "update_note": (self.tray.update_note if self.tray else "") or f"Now {VERSION}",
                "presets": [(k, p["label"]) for k, p in MCP_PRESETS.items()], "history": self.history_rows(),
                "diag_report": self.last_report, "timing": self.timing_text(),
                "lessons": self.lessons.as_text() if getattr(self, "lessons", None) else "",
                "replays": (f"{self.replays.count()} task(s) remembered" if getattr(self, "replays", None) and self.replays.count()
                            else ""),
                "mcp_findings": [f.line() for f in getattr(self.mcp, "findings", [])]}

    def save_settings(self, values: dict):
        old_ontop = self.settings.always_on_top
        ch = WU.apply(self.settings, values)
        if ch["autostart"] is not None and ch["autostart"] != AS.is_on():
            AS.set_on(ch["autostart"], launch_command())
        if self.settings.always_on_top != old_ontop and not self.web:
            self.apply_on_top()
        if ch["look"]:
            self._glass_now = self.glass_on()
            self.refresh_look()
            if self.glow:
                self.glow.state = "?"  # rebuild with the new setting
                self.glow_for(self.pill)
        self.voice.apply_settings(restart=True)
        self.start_telegram()  # 0.9: on/off, new token
        self._refresh_weather_async(force=True)
        if self.home_win:
            try:
                self.home_win.post({"type": "home", "home": self.home_state()})
            except RuntimeError:
                self.home_win = None
        if not self.web:  # the glass Settings window shows its own "Saved ✓"
            self.log("system", "Settings save ho gayi.")

    def settings_action(self, aid: str, values: dict, win):
        say = win.toast
        if aid == "check_ollama":
            url = str(values.get("ollama_url") or self.settings.ollama_url)
            want = str(values.get("model_ollama") or self.settings.model("ollama")).strip()
            try:
                models = OllamaClient.installed_models(url)
            except Exception:
                say(f"Ollama isn't running at that address. Install it from ollama.com, then run: ollama pull {want}")
                return
            have = want in models or (":" not in want and f"{want}:latest" in models)
            say("Ollama is running. Models: " + (", ".join(models) or "none yet") +
                ("" if have else f"\n'{want}' isn't downloaded: ollama pull {want}"))
        elif aid == "desktop_shortcut":
            say(make_desktop_shortcut())
        elif aid == "tg_pair":
            self.telegram_pair(win)
        elif aid == "tg_forget":
            self.settings.telegram_chat = 0
            win.status("tg_status", self.telegram_status())
            say("Telegram chat hata diya. Dobara Pair karna padega.")
        elif aid == "vid_setup":
            self.voiceid_setup(win)
        elif aid == "vid_remove":
            self.voiceid_remove(win)
        elif aid == "brief_now":
            self.morning_brief(manual=True)
            say("Brief aa raha hai…")
        elif aid == "weather_now":
            def wwork():
                line = self.weather_reply()
                wx.CallAfter(say, line)
            threading.Thread(target=wwork, name="weather", daemon=True).start()
        elif aid == "clear_keys":
            for k in ("claude", "gemini", "nvidia", "telegram"):
                self.settings.set_api_key(k, None)
            say("Saved keys deleted.")
        elif aid == "cal_client":
            with wx.FileDialog(win, "Google OAuth client file", wildcard="JSON (*.json)|*.json",
                               style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as fd:
                if fd.ShowModal() != wx.ID_OK:
                    return
                try:
                    cid, sec = read_client_file(Path(fd.GetPath()).read_text("utf-8"))
                except (OSError, ValueError, CalendarError) as ex:
                    say(f"That file didn't work: {ex}")
                    return
            self.gauth.set_client(cid, sec)
            win.status("cal_status", self.cal_status())
        elif aid == "cal_connect":
            if not self.gauth.client():
                say("Choose the OAuth client file first.")
                return
            import webbrowser
            win.status("cal_status", "Sign in in your browser (waiting up to 5 minutes)…")

            def work():
                try:
                    self.gauth.connect_interactive(webbrowser.open)
                    msg = "Google Calendar connected ✓ Now try: \"aaj ka schedule\"."
                except CalendarError as ex:
                    msg = str(ex)
                wx.CallAfter(self.log, "system", msg)
                wx.CallAfter(lambda: win and win.status("cal_status", self.cal_status()))
            threading.Thread(target=work, name="gcal-connect", daemon=True).start()
        elif aid == "cal_disconnect":
            self.gauth.disconnect()
            win.status("cal_status", self.cal_status())
        elif aid == "mcp_add":
            key = str(values.get("mcp_preset") or "")
            if key not in MCP_PRESETS:
                say("Choose a server first.")
                return
            folder = ""
            if MCP_PRESETS[key].get("needs_folder"):
                d = wx.DirDialog(win, MCP_PRESETS[key].get("folder_prompt") or "Kaunsa folder share karna hai? (sirf yahi folder padh/likh payega)",
                                 defaultPath=os.path.expanduser("~\\Documents"))
                if d.ShowModal() != wx.ID_OK:
                    return
                folder = d.GetPath()
            name = add_preset(self.mcp.path, key, folder)
            win.status("mcp_status", f"\"{name}\" added. Starting it…")
            self.settings_action("mcp_reload", values, win)
        elif aid == "lessons_clear":
            self.lessons.clear()
            win.status("lessons_status", "No lessons yet.")
        elif aid == "replays_clear":
            self.replays.clear()
            win.status("replays_status", "None yet.")
        elif aid == "phone_test":
            say("Phone pe ek test card bhej raha hoon (50 second tak)…")

            def work():
                a = self.phone.ask("Test from Friday: kya yeh card dikh raha hai?")
                msg = (f"Phone ne jawab diya: {a} ✓" if a else
                       "Phone se jawab nahi aaya. " + (self.phone.last_error or "PhoneBox chal raha hai? Ask on the phone on hai?"))
                wx.CallAfter(lambda: win and win.status("phone_status", msg))
            threading.Thread(target=work, name="phone-test", daemon=True).start()
        elif aid == "node_check":
            v = node_version()
            say(f"Node.js {v} found ✓ MCP servers can run." if v else
                "Node.js not found. Install the LTS version from nodejs.org, then restart Friday.")
        elif aid == "mcp_open":
            write_template(self.mcp.path)
            os.startfile(str(self.mcp.path))
        elif aid == "mcp_reload":
            if self.loop.running:
                say("A task is running. Reload once it has finished.")
                return
            win.status("mcp_status", "Starting MCP servers…")
            self.start_mcp(done=lambda: wx.CallAfter(lambda: win and win.status("mcp_status", self.mcp_summary())))
        elif aid == "check_updates":
            say("Checking for updates…")
            self.check_updates(manual=True)
        elif aid == "classic_settings":
            SettingsDialog(None, self).ShowModal()
        elif aid == "use_classic":
            self.settings._set("ui", "classic")
            say("Next time Friday opens in the old plain windows. To come back to glass: old Settings > General > "
                "tick \"Naya glass look\".")
        elif aid == "welcome_again":
            self.settings.onboarded = False
            win.section = "welcome"
            win.on_ready()
        elif aid == "history_clear":
            self.history.clear()
            win.refresh_history()
            say("History cleared.")
        elif aid == "diag_run":
            self.run_diagnostics(win)
        elif aid == "diag_copy":
            if not self.last_report:
                say("Run the check-up first.")
            elif self.copy_text(self.last_report):
                say("Report copied ✓ Paste it in the chat with Claude.")
            else:
                say("Couldn't reach the clipboard. Select the report text and press Ctrl+C.")
        elif aid == "diag_folder":
            try:
                os.startfile(str(app_dir()))
            except OSError as ex:
                say(f"Couldn't open the folder: {ex}")
        elif aid == "quit":
            self.quit()

    # --- 0.8 Flow-style bar: results as he types
    def launcher_query(self, q: str):
        from . import launcher_win as LW
        self.bar_query = q
        self.catalog.refresh()
        rows = LN.results(q, self.catalog.all(), self.picks)
        self._show_rows(q, rows)
        kw, rest = LN.parse_keyword(q)
        want_files = (kw == "files" or (not kw and not LN.looks_like_request(rest))) and len(rest) >= 3
        if want_files:
            def work():
                files = LW.search_files(rest)
                if files:
                    wx.CallAfter(self._files_found, q, files)
            threading.Thread(target=work, name="launcher-files", daemon=True).start()

    def _files_found(self, q: str, files):
        if q != self.bar_query or not self.pill.bar:
            return  # he typed on
        self._show_rows(q, LN.results(q, self.catalog.all(), self.picks, files=files))

    def _show_rows(self, q: str, rows):
        self.rows = {r.id: r for r in rows}
        self.pill.show_rows(q, [r.public() for r in rows])

    def launcher_pick(self, item_id: str, folder: bool = False):
        from . import launcher_win as LW
        it = self.rows.get(item_id)
        if it is None:
            return
        text = self.bar_query
        if it.kind == "ask":
            self.pill.show_rows(text, [])
            self.submit(it.target or text)
            return
        if it.kind == "calc":
            ok = self.copy_text(it.target)
            self.pill.show_rows(text, [])
            self.pill.show_answer(f"{it.target}" + ("  (copied ✓)" if ok else ""))
            return
        if it.kind == "web":
            import webbrowser
            webbrowser.open(it.target)
            self.pill.close_bar()
            return
        if it.kind == "cmd":
            act = it.target
            if it.id == "cmd:run":  # "> ipconfig": Friday runs it with his Allow + Windows' admin prompt
                self.pill.show_rows(text, [])
                self.submit(f"PowerShell mein ye command chalao aur result batao: {act}")
                return
            self.picks.add(it.id)
            if act == "lock":
                self.pill.close_bar()
                W.lock_pc()
            elif act.startswith("ask:"):
                self.pill.show_rows(text, [])
                self.submit(act[4:])
            elif act == "rovy:settings":
                self.pill.close_bar()
                self.open_settings("general")
            elif act == "rovy:diagnose":
                self.pill.close_bar()
                self.open_diagnostics()
            else:
                LW.open_target(it)
                self.pill.close_bar()
            return
        self.picks.add(it.id)
        ok = LW.open_folder(it) if folder else LW.open_target(it)
        if ok:
            self.history.add(text, "bar", f"Opened {it.title}")
            self._history_changed()
            self.pill.close_bar()
        else:
            self.pill.show_answer(f"{it.title} nahi khul paaya.", error=True)

    # --- check-up (0.7.2)
    def open_diagnostics(self):
        if not self.web:
            env = self.diag_env()

            def work():
                try:
                    text = D.report(env, D.run(env))
                except Exception:  # noqa: BLE001
                    text = "The check-up itself failed:\n" + D.mask(traceback.format_exc())[-1500:]
                self.last_report = text
                wx.CallAfter(self.log, "system", text)
            threading.Thread(target=work, name="diagnose", daemon=True).start()
            return
        self.open_settings("diagnostics")
        if self.settings_win:
            self.run_diagnostics(self.settings_win)

    def diag_env(self) -> "D.Env":
        st = self.settings
        key = st.api_key("gemini")
        model = st.model("gemini")
        auth = self.gauth
        cal = "connected" if auth.connected else ("client" if auth.client() else "none")

        def cal_token():
            try:
                auth.token()
                return ""
            except Exception as ex:  # noqa: BLE001
                return str(ex) or type(ex).__name__
        try:
            from . import perms
            mic = perms.mic_state()
        except Exception:  # noqa: BLE001
            mic = "unknown"
        webview = ""
        try:
            import wx.html2
            webview = wx.html2.WebView.GetBackendVersionInfo(wx.html2.WebViewBackendEdge).GetVersionString()
        except Exception:  # noqa: BLE001
            pass
        return D.Env(
            version=VERSION, windows=D.windows_version(), webview=webview, provider=st.provider,
            key_present=bool(key), model=model,
            gemini=(lambda: D.gemini_probe(key, model)) if key else None,
            internet=D.internet_probe, calendar=cal, calendar_token=cal_token if cal == "connected" else None,
            mcp_file=self.mcp.path.exists(), mcp_started=self.mcp.started,
            mcp=[(n, bool(s.session), s.error or "", len(s.tools)) for n, s in self.mcp.servers.items()],
            node=node_version() if self.mcp.servers else "", mic=mic, voice_on=st.voice_on,
            wake_error=getattr(self.voice, "wake_error", ""), wake_phrases=st.wake_phrases_text,
            wake_ignored=getattr(getattr(self.voice, "wake", None), "ignored", 0),
            wake_recent=list(getattr(getattr(self.voice, "wake", None), "recent", []) or []),
            meter_ok=bool(getattr(getattr(self.voice, "wake", None), "meter", None) is None
                          or self.voice.wake.meter.reliable() or not st.voice_on),
            meter_error=str(getattr(getattr(getattr(self.voice, "wake", None), "meter", None), "error", "") or ""),
            screen_read=st.screen_read, system_tools=st.system_tools, user_stop=st.user_stop,
            alt_space=bool(getattr(self, "alt_space", True)), edge_glow=st.edge_glow, folder=app_dir(),
            last_task=self.last_task, last_reason=getattr(self.loop, "last_reason", "") if self.last_task else "",
            recent=list(self.recent), previous_run=self.previous_run, timing=self.timing_text())

    def run_diagnostics(self, win):
        env = self.diag_env()
        win.status("diag_report", "Checking… (about 10 seconds)")

        def work():
            try:
                checks = D.run(env)
                text = D.report(env, checks)
            except Exception:  # noqa: BLE001 - the check-up itself must not crash Friday
                text = "The check-up itself failed:\n" + D.mask(traceback.format_exc())[-1500:]
            self.last_report = text

            def show():
                try:
                    if win:
                        win.status("diag_report", text)
                except RuntimeError:
                    pass
            wx.CallAfter(show)
        threading.Thread(target=work, name="diagnose", daemon=True).start()

    def copy_text(self, text: str) -> bool:
        if not wx.TheClipboard.Open():
            return False
        try:
            return wx.TheClipboard.SetData(wx.TextDataObject(text))
        finally:
            wx.TheClipboard.Close()

    def start_mcp(self, done=lambda: None):
        def work():
            try:
                self.mcp.start()
            except Exception as ex:  # never let a bad server take the app down
                wx.CallAfter(self.log, "error", f"MCP: {ex}")
            done()
        threading.Thread(target=work, name="mcp", daemon=True).start()

    def mcp_summary(self) -> str:
        if not self.mcp.path.exists():
            return "No MCP servers yet. Choose one below and press Add."
        if not self.mcp.started:
            return "MCP servers: starting (when Friday opens)…"
        lines = [f"{n}: " + (f"{len(s.tools)} tools ✓" if s.session else f"error: {s.error[:80]}")
                 for n, s in self.mcp.servers.items()]
        return "\n".join(lines) or "(none enabled)"

    # --- speech-to-speech (Gemini Live)
    def _make_live(self):
        st = self.settings
        key = st.api_key("gemini")
        if st.voice_engine != "live" or not key or self.gate.waiting or self.loop.running:
            return None  # classic voice for Allow/answers and while a task runs
        import datetime as _dt
        system = L.system_text(T.language_rule(st.reply_language), _dt.datetime.now().strftime("%A %d %b %Y, %I:%M %p"),
                               notes="\n".join(f"- {n}" for n in self.memory.notes()[:20]),
                               custom=st.custom_instructions)
        setup = L.setup_message(st.live_model, st.tts_voice, system)

        def heard(t):
            self.frame.add("user", "🎙 " + t)
            self.pill.transcript(t)
        return L.LiveSession(lambda url: wsclient.WebSocket.connect(url), key, setup, self._live_tool, L.Mic(),
                             self.live_player,
                             on_user_text=lambda t: wx.CallAfter(heard, t),
                             on_model_text=lambda t: wx.CallAfter(self.frame.add, "agent", "🔊 " + t),
                             status=lambda t: wx.CallAfter(self._voice_status, t), on_ready=V.chime,
                             idle_s=max(3, st.follow_up_s or 8), barge_in=st.live_barge_in)

    def _live_tool(self, text: str):
        """run_on_laptop from the Live model (its own thread): instant commands now, else the agent."""
        if self.loop.running:
            if I.normalize(text) in STOP_WORDS:
                wx.CallAfter(self.stop, "Stopped by voice")
                return L.ToolResult("Stopped the running task.")
            return L.ToolResult("The laptop is still busy with the previous task. Ask the user to wait or say stop.")
        action = I.parse(text)
        if action is not None and action.kind != "calendar_add":  # calendar adds ask Allow: agent path
            try:
                reply = self.instant.run(action)
            except Exception as ex:  # noqa: BLE001
                reply = f"It failed ({type(ex).__name__})."
            if reply is not None:
                self.memory.log_request(text)
                wx.CallAfter(self.frame.add, "agent", "⚡ " + reply)
                return L.ToolResult(reply)
        wx.CallAfter(self._start_loop, text)
        return L.ToolResult("Started it on the laptop; it can take a little while and the result will be spoken "
                            "when it's done. Tell the user in a few words that you're on it.", end_session=True)

    def apply_on_top(self):
        st = self.frame.GetWindowStyle()
        st = (st | wx.STAY_ON_TOP) if self.settings.always_on_top else (st & ~wx.STAY_ON_TOP)
        self.frame.SetWindowStyle(st)

    def quit(self):
        D.mark_clean_exit(app_dir())
        self.stop("App closed")
        for t in ("fg_timer", "look_timer", "update_timer", "brief_timer"):
            if getattr(self, t, None):
                getattr(self, t).Stop()
        if getattr(self, "telegram", None) is not None:
            self.telegram.stop()
        self.reminder_service.stop()
        self.voice.shutdown()
        self.watcher.close()
        try:
            self.mcp.stop()
        except Exception:
            pass
        for hk in (HK_SHOW, HK_STOP, HK_TALK, HK_BAR):
            try:
                self.frame.UnregisterHotKey(hk)
            except Exception:  # noqa: BLE001 - not registered in this UI
                pass
        if self.glow:
            try:
                self.glow.destroy()
            except Exception:  # noqa: BLE001 - never block Quit on the decoration
                pass
        if self.tray:
            self.tray.RemoveIcon()
            self.tray.Destroy()
            self.tray = None
        if self.settings_win:
            try:
                self.settings_win.Destroy()
            except RuntimeError:
                pass
        try:
            self.overlay.close()
        except Exception:  # noqa: BLE001
            pass
        self.pill.Destroy()
        self.frame.Destroy()
        wx.CallAfter(self.ExitMainLoop)

    # --- updates
    def check_updates(self, manual: bool = False):
        """Checks GitHub; installs by itself when the agent is idle. A version that needs new
        libraries downloads the whole portable folder (about 50 MB) and swaps it after a restart."""
        def work():
            try:
                info = updater.check_any(self.settings.update_urls)
            except Exception:
                if manual:  # automatic checks stay silent (offline, GitHub down)
                    wx.CallAfter(self.log, "system", "Update check abhi nahi ho paaya (internet ya GitHub). Baad mein phir try karunga.")
                return
            if not info:
                if manual:
                    wx.CallAfter(self.log, "system", f"Tumhare paas latest version hai ({VERSION}).")
                return
            if self.loop.running or self.voice.listening.is_set():
                return  # try again at the next check
            if not manual and self.update_quiet_reason():
                return  # 0.9: never restart during a test on his calendar or a full-screen app
            v = str(info.get("version"))
            try:
                if updater.needs_full(info):
                    if not updater.can_full_update():
                        wx.CallAfter(self.log, "system", f"Version {v} aaya hai; portable zip ek baar download karo.")
                        return
                    wx.CallAfter(self.log, "system", f"Version {v} download ho raha hai (~50 MB, background mein)…")
                    script = updater.prepare_full(info)
                    wx.CallAfter(self._restart_full, v, str(script))
                    return
                if not updater.can_self_update():
                    return
                v = updater.apply(info)
            except Exception as ex:
                wx.CallAfter(self.log, "error", f"Update nahi ho paaya: {ex}")
                return
            wx.CallAfter(self._restart, v)
        threading.Thread(target=work, daemon=True).start()

    def _note_update(self, v: str):
        self.settings._set("last_update", {"from": VERSION, "to": v})

    def _restart_full(self, v: str, script: str):
        if self.loop.running:
            return
        self._note_update(v)
        self.frame.add("system", f"Version {v} ready. Restart ho raha hoon (settings aur key same rahenge)…")
        # cwd outside the app folder, or Windows won't let the script move it
        subprocess.Popen(["cmd.exe", "/c", script], cwd=os.path.dirname(script),
                         creationflags=0x08000000 | 0x00000008)  # no window, detached
        wx.CallLater(500, self.quit)

    def _restart(self, v: str):
        self._note_update(v)
        self.frame.add("system", f"Updated to {v}. Restart ho raha hoon…")
        shown = (self.settings_win is not None or self.home_visible()) if self.web else self.frame.IsShown()
        args = launch_command() + ["--after-update"] + (["--background"] if not shown else [])
        subprocess.Popen(args, creationflags=0x00000008)  # DETACHED_PROCESS
        wx.CallLater(500, self.quit)


_MUTEX = None


MUTEX_NAME = "Local\\Rovy-single-instance"  # kept from Rovy: one app, old and new


def _take_mutex():
    """The single-instance lock, or None if another Friday holds it."""
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        if h:
            k32.CloseHandle(h)
        return None
    return h


def _end_stuck_rovy() -> int:
    """Ends Friday processes that hold the lock but no longer answer (for example the old version that
    was still closing when an update restarted Friday). Only processes started from this same Friday
    python (its own folder) are touched, plus their orphaned wake word listener."""
    import ctypes
    from ctypes import wintypes
    me = os.path.normcase(os.path.abspath(sys.executable))
    psapi = ctypes.WinDLL("psapi")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    arr = (wintypes.DWORD * 4096)()
    got = wintypes.DWORD()
    if not psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(got)):
        return 0
    n = 0
    for pid in arr[: got.value // ctypes.sizeof(wintypes.DWORD)]:
        if not pid or pid == os.getpid():
            continue
        path = W.process_path(pid)
        if not path or os.path.normcase(os.path.abspath(path)) != me:
            continue
        h = k32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
        if h:
            n += bool(k32.TerminateProcess(h, 1))
            k32.CloseHandle(h)
    try:  # its wake word listener (a powershell child) would keep the mic open
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | "
                        "Where-Object { $_.CommandLine -like '*windowsagent*wake.ps1*' } | "
                        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                       capture_output=True, timeout=20, creationflags=0x08000000)
    except Exception:  # noqa: BLE001
        pass
    return n


_PREVIOUS_RUN = ""  # set by main(): "Friday closed without quitting last time" note


def _single_instance() -> bool:
    """True if this process may run Friday. If Friday already runs, its main window is brought up and this
    process ends. 0.7.1: after an update (or at start-up) the old process may still be closing, so a
    --background start waits for it; and a Start menu click that nobody answers ends the stuck Friday
    and starts fresh, instead of doing nothing."""
    import time
    global _MUTEX
    _MUTEX = _take_mutex()
    if _MUTEX:
        return True
    if "--background" in sys.argv or "--after-update" in sys.argv:
        for _ in range(60):  # up to 30 s for the old process to close
            time.sleep(0.5)
            _MUTEX = _take_mutex()
            if _MUTEX:
                return True
        return False
    req = app_dir() / OPEN_REQUEST
    try:  # a running Friday 0.7+ sees this within a second and opens its main window
        req.write_text("1", "utf-8")
    except OSError:
        pass
    import ctypes
    hwnd = ctypes.windll.user32.FindWindowW(None, APP_NAME) or ctypes.windll.user32.FindWindowW(None, f"{APP_NAME} {VERSION}")
    if hwnd:
        ctypes.windll.user32.ShowWindow(hwnd, 5)  # SW_SHOW
        W.force_foreground(hwnd)
    for _ in range(10):
        time.sleep(0.4)
        if not req.exists():
            # the running Friday answered. 0.7.2: but an old Friday that is restarting for an update also
            # answers and then quits; if the lock comes free within a few seconds, this process is the
            # new Friday (before this fix an update from 0.7.0 could leave no Friday running)
            for _ in range(20):
                time.sleep(0.4)
                _MUTEX = _take_mutex()
                if _MUTEX:
                    return True
            return False
    _end_stuck_rovy()  # nobody answered in 4 s: an old or stuck Friday holds the lock
    for _ in range(30):
        time.sleep(0.5)
        _MUTEX = _take_mutex()
        if _MUTEX:
            try:
                req.unlink()
            except OSError:
                pass
            return True
    return False


def main():
    if os.name != "nt":
        print("Friday runs on Windows only.")
        return
    W.set_dpi_aware()
    if not _single_instance():
        return
    global _PREVIOUS_RUN
    folder = app_dir()
    D.install_crash_logging(folder, VERSION)
    if not os.environ.get("WINDOWSAGENT_SHOTS"):
        _PREVIOUS_RUN = D.mark_running(folder, VERSION)
    try:
        app = AgentApp(False)
        app.MainLoop()
    except Exception:
        (app_dir() / "crash.log").write_text(traceback.format_exc(), "utf-8")
        D.record_error(app_dir(), "Friday stopped with an error", traceback.format_exc())
        raise
    # Quit means gone: no thread left behind may keep the process (and the single-instance lock) alive
    if not os.environ.get("WINDOWSAGENT_SHOTS"):
        os._exit(0)
