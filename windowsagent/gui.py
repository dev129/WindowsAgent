"""L4: the chat window, the status pill, hotkeys, voice, reminders and settings (wxPython).

Ctrl+Alt+Space  show the chat (works from any app)
Ctrl+Alt+J      talk now (push-to-talk)
Ctrl+Alt+Q      stop the agent (also: Esc twice, moving the mouse yourself, "Hey Jarvis stop")
Mouse to the top-left corner of the screen  emergency stop"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path

import wx

from . import VERSION
from . import gate as G
from . import instant as I
from . import live as L, tools as T, ui_theme as UT, updater, voice as V, winapi as W, wsclient
from .agent import AgentLoop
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

HK_SHOW, HK_STOP, HK_TALK = 101, 102, 103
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
        super().__init__(None, title="WindowsAgent status",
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
        super().__init__(None, title=f"WindowsAgent {VERSION}", size=(460, 680), style=style)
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
        self.title = wx.StaticText(self.header, label="WindowsAgent")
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

    def on_close(self, e):
        if e.CanVeto() and self.app.loop.running:
            self.Hide()  # keep working in the background; Ctrl+Alt+Space brings it back
            e.Veto()
            return
        self.app.quit()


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
        nb.AddPage(v, "Voice & Jarvis")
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
                                      "Your skills: %APPDATA%\\WindowsAgent\\skills\\<name>\\SKILL.md")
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
        wx.MessageBox(text, "WindowsAgent", parent=self)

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
                  "Node.js nahi mila. https://nodejs.org se LTS install karo, phir WindowsAgent restart karo.")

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

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _cmdline() -> str:
    return " ".join(f'"{c}"' for c in launch_command())


def is_autostart() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "WindowsAgent")
            return True
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, "WindowsAgent", 0, winreg.REG_SZ, _cmdline() + " --background")
            else:
                try:
                    winreg.DeleteValue(k, "WindowsAgent")
                except OSError:
                    pass
    except OSError:
        pass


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
        """Saves the front window (not a password/banking one) as a PNG in Pictures\\WindowsAgent."""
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
        folder = Path(os.path.expanduser("~")) / "Pictures" / "WindowsAgent"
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


class AgentApp(wx.App):
    def OnInit(self):
        from .uia import WindowsDevice  # Windows only
        self.settings = Settings()
        self.shots_dir = os.environ.get("WINDOWSAGENT_SHOTS", "")
        if self.shots_dir:  # CI screenshots: let the screen grab see our windows
            W.exclude_from_capture = lambda h: False
        if UT.palette(self.settings.theme, UT.system_prefers_dark())["dark"]:
            try:
                self.MSWEnableDarkMode()  # wx 3.3: dark native controls
            except Exception:  # noqa: BLE001 - older wx
                pass
        self.gate = G.UserGate(on_wait=lambda k, m, s: wx.CallAfter(self._on_wait, k, m, s),
                               on_done=lambda: wx.CallAfter(self._on_wait_done))
        self.device = WindowsDevice()
        folder = app_dir()
        self.memory = MemoryStore(folder)
        self.reminder_store = ReminderStore(folder)
        self.skills = SkillLibrary(folder / "skills")
        self.arranger = WindowArranger(W.LayoutBackend())
        self.gauth = GoogleAuth(self.settings)
        self.calendar = CalendarClient(self.gauth)
        self.watcher = InterruptWatcher(W.esc_down, W.cursor)
        W.on_own_input = self.watcher.note_own_input
        self.watcher.start()
        self.mcp = McpHub(folder / "mcp.json", log=lambda k, t: wx.CallAfter(self.frame.add, k, t))
        self.overlay = OverlayWindow()
        self.live_player = L.Player()
        self.last_spoken = False
        self.loop = AgentLoop(self.settings, self.device, self.gate,
                              log=lambda k, t: wx.CallAfter(self.frame.add, k, t),
                              status=lambda s: wx.CallAfter(self._status, s),
                              arranger=self.arranger, memory=self.memory, reminder_store=self.reminder_store,
                              skills=self.skills, interrupt=self.watcher, calendar=self.calendar,
                              mcp=self.mcp, overlay=OverlayProxy(self))
        self.instant = I.InstantRunner(WindowsSystem(self.device, self.arranger), self.arranger, self.memory,
                                       self.reminder_store, calendar=self.calendar,
                                       confirm=lambda q: self.gate.confirm(q) == G.ALLOW)
        self.gemini_voice = V.GeminiVoice(lambda: self.settings.api_key("gemini"), lambda: self.settings.voice_model,
                                          lambda: self.settings.tts_model, lambda: self.settings.tts_voice)
        self.speaker = V.Speaker(self.gemini_voice, lambda: self.settings.voice_replies,
                                 log=lambda t: wx.CallAfter(self.frame.add, "system", t))
        self.voice = V.VoiceController(self.settings, self.gemini_voice, self.speaker,
                                       on_text=lambda t: wx.CallAfter(self.submit, t, True),
                                       on_stop=lambda: wx.CallAfter(self.stop, "Stopped by voice"),
                                       status=lambda t: wx.CallAfter(self._voice_status, t),
                                       log=lambda k, t: wx.CallAfter(self.frame.add, k, t),
                                       busy=lambda: self.loop.running, make_live=self._make_live)
        self.reminder_service = ReminderService(self.reminder_store, lambda item: wx.CallAfter(self._remind, item))
        self.loop.on_finished = lambda summary, ok: wx.CallAfter(self._finished, summary, ok)
        self.frame = ChatFrame(self)
        self.pill = StatusPill()
        self.device.before_input = self.pill.avoid
        self.frame.RegisterHotKey(HK_SHOW, wx.MOD_CONTROL | wx.MOD_ALT, wx.WXK_SPACE)
        self.frame.RegisterHotKey(HK_STOP, wx.MOD_CONTROL | wx.MOD_ALT, ord("Q"))
        self.frame.RegisterHotKey(HK_TALK, wx.MOD_CONTROL | wx.MOD_ALT, ord("J"))
        self.fg_timer = wx.Timer()
        self.fg_timer.Bind(wx.EVT_TIMER, lambda e: self.device.note_foreground(W.foreground()))
        self.fg_timer.Start(400)
        self.from_hotkey = False
        if "--background" not in sys.argv:
            self.frame.Show()
            W.exclude_from_capture(self.frame.GetHandle())
        self._welcome()
        if getattr(self.frame, "logo", None) is not None:
            self.pill.SetIcon(self.frame.GetIcon())
        threading.Thread(target=self._ensure_start_menu, name="shortcut", daemon=True).start()
        if self.shots_dir:
            wx.CallLater(2500, self._take_shots)
        self.voice.apply_settings()
        self.reminder_service.start()
        if self.settings.auto_update:
            wx.CallLater(4000, self.check_updates)
            self.update_timer = wx.Timer()
            self.update_timer.Bind(wx.EVT_TIMER, lambda e: self.check_updates())
            self.update_timer.Start(6 * 3600 * 1000)
        return True

    def _ensure_start_menu(self):
        if getattr(sys, "frozen", False):
            return
        from . import shortcuts
        try:
            msg = shortcuts.ensure_start_menu(launch_command(), self.settings)
        except Exception:  # noqa: BLE001 - never block start-up on a shortcut
            return
        if msg:
            wx.CallAfter(self.frame.add, "system", msg)

    def _take_shots(self):  # pragma: no cover - CI only
        """Screenshots of the chat (light + dark) and two Settings tabs, then quit."""
        from PIL import ImageGrab
        out = Path(self.shots_dir)
        out.mkdir(parents=True, exist_ok=True)
        f = self.frame
        f.messages = []
        f.SetSize((460, 680))
        f.SetPosition((40, 40))
        demo = [("user", "Chrome aur Notepad side by side laga do"),
                ("agent", "⚡ Windows side by side laga di."),
                ("user", "🎙 kal 3 baje Paper B review calendar mein daal do"),
                ("system", "Calendar: kal 3:00 PM-3:30 PM free hai"),
                ("agent", "🔊 Calendar mein daal diya: Sun 20 Dec 3:00 PM-3:30 PM: Paper B review."),
                ("action", "Opened youtube.com in the browser."),
                ("agent", "YouTube pe lofi chal raha hai. Aur kuch?")]

        def grab(win, name):
            win.Raise()
            wx.SafeYield()
            r = win.GetScreenRect()
            ImageGrab.grab(bbox=(r.x, r.y, r.x + r.width, r.y + r.height), all_screens=True).save(out / name)

        def step(i=0):
            if i == 0:
                self.settings.theme = "light"
                f.apply_theme()
                for k, t in demo:
                    f.add(k, t)
                f.set_state("listening")
                wx.CallLater(800, step, 1)
            elif i == 1:
                grab(f, "1-chat-light.png")
                self.settings.theme = "dark"
                f.apply_theme()
                f.set_state("speaking")
                wx.CallLater(800, step, 2)
            elif i == 2:
                grab(f, "2-chat-dark.png")
                self.settings.theme = "light"
                f.apply_theme()
                d = self._shot_dialog = SettingsDialog(f, self)
                d.SetPosition((520, 40))
                d.nb.SetSelection(1)
                d.Show()
                wx.CallLater(800, step, 3)
            elif i == 3:
                grab(self._shot_dialog, "3-settings-voice.png")
                self._shot_dialog.nb.SetSelection(3)
                wx.CallLater(800, step, 4)
            else:
                grab(self._shot_dialog, "4-settings-mcp.png")
                self._shot_dialog.Destroy()
                self.quit()
        step()

    def _welcome(self):
        f = self.frame
        f.add("system", f"WindowsAgent {VERSION}. Type what you want done, e.g. \"open Chrome and search IRCTC train timings\".")
        f.add("system", "Ctrl+Alt+Space opens this chat from any app. Ctrl+Alt+Q stops. Mouse to the top-left corner = emergency stop.")
        f.add("system", "Logins, passwords, OTPs and payments are always yours: I stop, stop reading the screen, and wait for Continue.")
        f.add("system", "Naya: \"volume 40\", \"Chrome aur Notepad side by side\", \"7 baje yaad dila dena…\", \"yaad rakhna…\". "
                        "Ctrl+Alt+J = bolo. Esc do baar ya mouse hilao = ruk jaunga. Wake word: Settings > Voice & Jarvis.")
        if NEEDS_KEY[self.settings.provider] and not self.settings.api_key(self.settings.provider):
            f.add("error", f"No {self.settings.provider_name} API key yet. Open Settings and paste one, "
                           "or pick Ollama to run a model on this laptop.")

    # --- agent callbacks (on the GUI thread)
    def _status(self, s: str):
        warn = s.startswith("Your turn") or s.startswith("Waiting for your")
        self.frame.set_state("waiting" if warn else "working", "Tumhari baari" if warn else "Kaam chalu")
        self.pill.set_text(("WindowsAgent · " + s) + ("  (Ctrl+Alt+Q stops)" if not warn else ""), warn)

    def _on_wait(self, kind, message, soft):
        self.frame.show_wait(kind, message, soft)
        if kind == "handoff":
            self.frame.add("system", "Your turn: " + message)
            self.pill.set_text("Your turn: " + message + " · press Continue in chat (Ctrl+Alt+Space)", True)
            if not self.frame.IsShown():
                self.frame.ShowWithoutActivating()  # the app you log in to keeps the focus
                W.exclude_from_capture(self.frame.GetHandle())
        else:
            self.show_chat()
            if kind == "ask":
                self.speaker.say(message)
            elif kind == "confirm":
                self.speaker.say("Allow karun? " + message.splitlines()[0])

    def _on_wait_done(self):
        self.frame.hide_wait()

    def _finished(self, summary, ok):
        if summary:
            self.speaker.say(summary)
        if self.last_spoken:
            self.last_spoken = False
            self.voice.follow_up()
        self.frame.set_running(False)
        self.frame.hide_wait()
        self.pill.Hide()
        self.show_chat()

    # --- user actions
    def submit(self, text: str, spoken: bool = False):
        self.last_spoken = spoken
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
        if self.loop.running:
            if I.normalize(text) in STOP_WORDS:
                self.stop("Stopped by you")
                return
            self.frame.add("system", "Still working on the last task. Press Stop first, or wait.")
            return
        action = I.parse(text)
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
        self._start_loop(text)

    def _instant_done(self, text: str, reply: str | None, from_hotkey: bool):
        if reply is None:  # not something the fast path can do: let the AI loop handle it
            self.from_hotkey = from_hotkey
            self._start_loop(text)
            return
        self.memory.log_request(text)
        self.frame.add("user", text)
        self.frame.add("agent", "⚡ " + reply)
        self.speaker.say(reply)
        if self.last_spoken:
            self.last_spoken = False
            self.voice.follow_up()

    def _start_loop(self, text: str):
        self.frame.set_running(True)
        self.loop.start(text, from_current_window=self.from_hotkey)
        self.from_hotkey = False

    def _voice_status(self, t: str):
        if not self.loop.running:
            self.frame.set_state(UT.voice_state(t))
        self.pill.set_text("WindowsAgent · " + t)
        if not (t.startswith("Sun raha") or t.startswith("Samajh raha")):
            wx.CallLater(2500, self._hide_pill_if_idle)

    def _hide_pill_if_idle(self):
        if not self.loop.running and not self.voice.listening.is_set():
            self.pill.Hide()

    def _remind(self, item: dict):
        text = item.get("text") or "Reminder"
        late = " (thoda late, app band tha)" if item.get("missed") else ""
        self.frame.add("agent", f"⏰ Yaad dila raha hoon: {text}{late}")
        try:
            import wx.adv
            n = wx.adv.NotificationMessage("WindowsAgent reminder", text)
            n.Show(timeout=15)
        except Exception:
            pass
        self.speaker.say(f"Yaad dila raha hoon: {text}")
        if not self.frame.IsShown():
            self.frame.ShowWithoutActivating()

    def answer(self, a: str):
        self.gate.press(a)

    def stop(self, reason: str = "Stopped by you"):
        self.voice.stop_live()
        if self.loop.running:
            self.loop.stop(reason)

    def show_chat(self, from_hotkey: bool = False):
        # Opened with the hotkey from another app: "this"/"here" in the next task means that app.
        self.from_hotkey = from_hotkey and W.root(W.foreground()) != W.root(self.frame.GetHandle())
        self.frame.Show()
        self.frame.Raise()
        self.frame.Iconize(False)
        W.force_foreground(self.frame.GetHandle())
        W.exclude_from_capture(self.frame.GetHandle())
        self.frame.input.SetFocus()
        if self.mcp.path.exists():
            self.start_mcp()

    def start_mcp(self, done=lambda: None):
        def work():
            try:
                self.mcp.start()
            except Exception as ex:  # never let a bad server take the app down
                wx.CallAfter(self.frame.add, "error", f"MCP: {ex}")
            done()
        threading.Thread(target=work, name="mcp", daemon=True).start()

    def mcp_summary(self) -> str:
        if not self.mcp.path.exists():
            return "No MCP servers yet. Click Open mcp.json to add one."
        if not self.mcp.started:
            return "MCP servers: starting…"
        lines = [f"{n}: " + (f"{len(s.tools)} tools ✓" if s.session else f"error: {s.error[:80]}")
                 for n, s in self.mcp.servers.items()]
        return "MCP servers:\n" + ("\n".join(lines) or "(none enabled)")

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
        return L.LiveSession(lambda url: wsclient.WebSocket.connect(url), key, setup, self._live_tool, L.Mic(),
                             self.live_player,
                             on_user_text=lambda t: wx.CallAfter(self.frame.add, "user", "🎙 " + t),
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
        self.stop("App closed")
        self.fg_timer.Stop()
        self.reminder_service.stop()
        self.voice.shutdown()
        self.watcher.close()
        try:
            self.mcp.stop()
        except Exception:
            pass
        for hk in (HK_SHOW, HK_STOP, HK_TALK):
            self.frame.UnregisterHotKey(hk)
        self.pill.Destroy()
        self.frame.Destroy()

    # --- updates
    def check_updates(self, manual: bool = False):
        """Checks the releases repo; installs by itself when the agent is idle. A version that needs new
        libraries downloads the whole portable folder (about 50 MB) and swaps it after a restart."""
        def work():
            try:
                info = updater.check_any(self.settings.update_urls)
            except Exception:
                # automatic checks stay silent (e.g. the releases repo is private or the laptop is offline)
                if manual:
                    wx.CallAfter(self.frame.add, "system", "Update check abhi available nahi hai (releases page "
                                 "nahi khula). Naya version aaye toh zip se ek baar install kar lena.")
                return
            if not info:
                if manual:
                    wx.CallAfter(self.frame.add, "system", f"You have the latest version ({VERSION}).")
                return
            if self.loop.running or self.voice.listening.is_set():
                return  # try again at the next check
            v = str(info.get("version"))
            try:
                if updater.needs_full(info):
                    if not updater.can_full_update():
                        wx.CallAfter(self.frame.add, "system", f"Version {v} is out; download the portable zip once from the releases page.")
                        return
                    wx.CallAfter(self.frame.add, "system", f"Version {v} download ho raha hai (~50 MB, background mein)…")
                    script = updater.prepare_full(info)
                    wx.CallAfter(self._restart_full, v, str(script))
                    return
                if not updater.can_self_update():
                    return
                v = updater.apply(info)
            except Exception as ex:
                wx.CallAfter(self.frame.add, "error", f"Update failed: {ex}")
                return
            wx.CallAfter(self._restart, v)
        threading.Thread(target=work, daemon=True).start()

    def _restart_full(self, v: str, script: str):
        if self.loop.running:
            return
        self.frame.add("system", f"Version {v} ready. Restart ho raha hoon (settings aur key same rahenge)…")
        # cwd outside the app folder, or Windows won't let the script move it
        subprocess.Popen(["cmd.exe", "/c", script], cwd=os.path.dirname(script),
                         creationflags=0x08000000 | 0x00000008)  # no window, detached
        wx.CallLater(500, self.quit)

    def _restart(self, v: str):
        self.frame.add("system", f"Updated to {v}. Restarting…")
        subprocess.Popen(launch_command(), creationflags=0x00000008)  # DETACHED_PROCESS
        wx.CallLater(500, self.quit)


_MUTEX = None


def _single_instance() -> bool:
    """False if WindowsAgent is already running; then its chat window is brought up instead."""
    import ctypes
    global _MUTEX
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    _MUTEX = k32.CreateMutexW(None, False, "Local\\WindowsAgent-single-instance")
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return True
    hwnd = ctypes.windll.user32.FindWindowW(None, f"WindowsAgent {VERSION}")
    if hwnd:
        ctypes.windll.user32.ShowWindow(hwnd, 5)  # SW_SHOW
        W.force_foreground(hwnd)
    return False


def main():
    if os.name != "nt":
        print("WindowsAgent runs on Windows only.")
        return
    W.set_dpi_aware()
    if not _single_instance():
        return
    try:
        app = AgentApp(False)
        app.MainLoop()
    except Exception:
        (app_dir() / "crash.log").write_text(traceback.format_exc(), "utf-8")
        raise
