"""L4: the chat window, the status pill, hotkeys and settings (wxPython).

Ctrl+Alt+Space  show the chat (works from any app)
Ctrl+Alt+Q      stop the agent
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
from . import updater, winapi as W
from .agent import AgentLoop
from .config import DEFAULT_MODELS, EFFORTS, NEEDS_KEY, PROVIDERS, Settings, app_dir
from .llm import OllamaClient

HK_SHOW, HK_STOP = 101, 102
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
    def __init__(self, app: "AgentApp"):
        style = wx.DEFAULT_FRAME_STYLE | (wx.STAY_ON_TOP if app.settings.always_on_top else 0)
        super().__init__(None, title=f"WindowsAgent {VERSION}", size=(430, 640), style=style)
        self.app = app
        p = wx.Panel(self)
        self.log = wx.TextCtrl(p, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2 | wx.TE_AUTO_URL)
        self.log.SetFont(wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))

        # wait bar: shown while the agent waits for you
        self.wait_panel = wx.Panel(p)
        self.wait_panel.SetBackgroundColour(wx.Colour(255, 243, 205))
        self.wait_text = wx.StaticText(self.wait_panel, label="")
        self.btn_continue = wx.Button(self.wait_panel, label="Continue (I'm done)")
        self.btn_safe = wx.Button(self.wait_panel, label="Screen is safe")
        self.btn_allow = wx.Button(self.wait_panel, label="Allow")
        self.btn_deny = wx.Button(self.wait_panel, label="Deny")
        ws = wx.BoxSizer(wx.VERTICAL)
        ws.Add(self.wait_text, 0, wx.ALL | wx.EXPAND, 6)
        bs = wx.BoxSizer()
        for b in (self.btn_continue, self.btn_safe, self.btn_allow, self.btn_deny):
            bs.Add(b, 0, wx.RIGHT, 6)
        ws.Add(bs, 0, wx.LEFT | wx.BOTTOM, 6)
        self.wait_panel.SetSizer(ws)
        self.wait_panel.Hide()

        self.input = wx.TextCtrl(p, style=wx.TE_PROCESS_ENTER)
        self.input.SetHint("Kya karna hai? e.g. open YouTube and play lofi")
        self.btn_send = wx.Button(p, label="Send")
        self.btn_mic = wx.Button(p, label="Mic", size=(48, -1))
        self.btn_stop = wx.Button(p, label="Stop")
        self.btn_settings = wx.Button(p, label="Settings")
        self.btn_stop.Disable()

        row = wx.BoxSizer()
        row.Add(self.input, 1, wx.EXPAND | wx.RIGHT, 4)
        row.Add(self.btn_mic, 0, wx.RIGHT, 4)
        row.Add(self.btn_send, 0)
        row2 = wx.BoxSizer()
        row2.Add(self.btn_stop, 0, wx.RIGHT, 6)
        row2.AddStretchSpacer()
        row2.Add(self.btn_settings, 0)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(self.log, 1, wx.EXPAND | wx.ALL, 6)
        s.Add(self.wait_panel, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        s.Add(row2, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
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

    def add(self, kind: str, text: str):
        self.log.SetDefaultStyle(wx.TextAttr(COLORS.get(kind, wx.BLACK)))
        self.log.AppendText(PREFIX.get(kind, "") + text.rstrip() + "\n")
        self.log.ShowPosition(self.log.GetLastPosition())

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
        self.btn_stop.Enable(running)

    def on_send(self, _e):
        text = self.input.GetValue().strip()
        if not text:
            return
        self.input.SetValue("")
        self.app.submit(text)

    def on_mic(self, _e):
        # Windows voice typing (Win+H) types into the focused box.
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
        p = self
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

        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(g, 0, wx.EXPAND | wx.ALL, 10)
        s.Add(note, 0, wx.LEFT | wx.RIGHT, 10)
        s.Add(tools, 0, wx.ALL, 10)
        s.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(s)
        self.SetMinSize((520, -1))
        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)

    def _msg(self, text):
        wx.MessageBox(text, "WindowsAgent", parent=self)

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
        set_autostart(self.autostart.GetValue())
        self.app.apply_on_top()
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
    cmd = launch_command()
    target, args = cmd[0], " ".join(f'"{c}"' for c in cmd[1:])
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut("
          "[Environment]::GetFolderPath('Desktop')+'\\WindowsAgent.lnk');"
          f"$s.TargetPath='{target}';$s.Arguments='{args}';"
          f"$s.WorkingDirectory='{Path(target).parent}';$s.Save()")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, creationflags=0x08000000)
    return "Shortcut added to your desktop." if r.returncode == 0 else "Could not make the shortcut."


# ---------------------------------------------------------------------- app

class AgentApp(wx.App):
    def OnInit(self):
        from .uia import WindowsDevice  # Windows only
        self.settings = Settings()
        self.gate = G.UserGate(on_wait=lambda k, m, s: wx.CallAfter(self._on_wait, k, m, s),
                               on_done=lambda: wx.CallAfter(self._on_wait_done))
        self.device = WindowsDevice()
        self.loop = AgentLoop(self.settings, self.device, self.gate,
                              log=lambda k, t: wx.CallAfter(self.frame.add, k, t),
                              status=lambda s: wx.CallAfter(self._status, s))
        self.loop.on_finished = lambda summary, ok: wx.CallAfter(self._finished, summary, ok)
        self.frame = ChatFrame(self)
        self.pill = StatusPill()
        self.device.before_input = self.pill.avoid
        self.frame.RegisterHotKey(HK_SHOW, wx.MOD_CONTROL | wx.MOD_ALT, wx.WXK_SPACE)
        self.frame.RegisterHotKey(HK_STOP, wx.MOD_CONTROL | wx.MOD_ALT, ord("Q"))
        self.fg_timer = wx.Timer()
        self.fg_timer.Bind(wx.EVT_TIMER, lambda e: self.device.note_foreground(W.foreground()))
        self.fg_timer.Start(400)
        self.from_hotkey = False
        if "--background" not in sys.argv:
            self.frame.Show()
            W.exclude_from_capture(self.frame.GetHandle())
        self._welcome()
        if self.settings.auto_update:
            wx.CallLater(4000, self.check_updates)
        return True

    def _welcome(self):
        f = self.frame
        f.add("system", f"WindowsAgent {VERSION}. Type what you want done, e.g. \"open Chrome and search IRCTC train timings\".")
        f.add("system", "Ctrl+Alt+Space opens this chat from any app. Ctrl+Alt+Q stops. Mouse to the top-left corner = emergency stop.")
        f.add("system", "Logins, passwords, OTPs and payments are always yours: I stop, stop reading the screen, and wait for Continue.")
        if NEEDS_KEY[self.settings.provider] and not self.settings.api_key(self.settings.provider):
            f.add("error", f"No {self.settings.provider_name} API key yet. Open Settings and paste one, "
                           "or pick Ollama to run a model on this laptop.")

    # --- agent callbacks (on the GUI thread)
    def _status(self, s: str):
        warn = s.startswith("Your turn") or s.startswith("Waiting for your")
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

    def _on_wait_done(self):
        self.frame.hide_wait()

    def _finished(self, summary, ok):
        self.frame.set_running(False)
        self.frame.hide_wait()
        self.pill.Hide()
        self.show_chat()

    # --- user actions
    def submit(self, text: str):
        if self.gate.waiting == "ask":
            self.frame.add("user", text)
            self.gate.press(G.REPLY, text)
            return
        if self.loop.running:
            self.frame.add("system", "Still working on the last task. Press Stop first, or wait.")
            return
        self.frame.set_running(True)
        self.loop.start(text, from_current_window=self.from_hotkey)
        self.from_hotkey = False

    def answer(self, a: str):
        self.gate.press(a)

    def stop(self, reason: str = "Stopped by you"):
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

    def apply_on_top(self):
        st = self.frame.GetWindowStyle()
        st = (st | wx.STAY_ON_TOP) if self.settings.always_on_top else (st & ~wx.STAY_ON_TOP)
        self.frame.SetWindowStyle(st)

    def quit(self):
        self.stop("App closed")
        self.fg_timer.Stop()
        for hk in (HK_SHOW, HK_STOP):
            self.frame.UnregisterHotKey(hk)
        self.pill.Destroy()
        self.frame.Destroy()

    # --- updates
    def check_updates(self, manual: bool = False):
        def work():
            try:
                info = updater.check(self.settings.update_url)
            except Exception as ex:
                if manual:
                    wx.CallAfter(self.frame.add, "system", f"Could not check for updates ({ex.__class__.__name__}).")
                return
            if not info:
                if manual:
                    wx.CallAfter(self.frame.add, "system", f"You have the latest version ({VERSION}).")
                return
            if not updater.can_self_update():
                wx.CallAfter(self.frame.add, "system", f"Version {info.get('version')} is out. Download it from the GitHub page.")
                return
            if self.loop.running:
                return
            try:
                v = updater.apply(info)
            except Exception as ex:
                wx.CallAfter(self.frame.add, "error", f"Update failed: {ex}")
                return
            wx.CallAfter(self._restart, v)
        threading.Thread(target=work, daemon=True).start()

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
