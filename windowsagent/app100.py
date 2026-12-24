"""1.0: the app side of Friday 1.0 (lessons, known topics, phone approvals via PhoneBox, phone mirroring via
scrcpy, a brief before meetings, voice typing). Kept apart from gui.py like app09."""
from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import threading
from pathlib import Path

import wx

from . import known, lessons, meetbrief, replay
from .config import app_dir
from .phonebox import PhoneApprover

HK_VTYPE = 105


def find_scrcpy() -> str | None:
    found = shutil.which("scrcpy")
    if found:
        return found
    roots = [Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages",
             Path(os.environ.get("LOCALAPPDATA", "")) / "Programs", Path("C:/")]
    for r in roots:
        try:
            for p in r.glob("*scrcpy*/**/scrcpy.exe"):
                return str(p)
        except OSError:
            continue
    return None


class App100:
    def init100(self):
        self.lessons = lessons.Lessons(app_dir() / "lessons.json")
        self.loop.lessons = self.lessons
        self.replays = replay.ReplayStore(app_dir())  # 1.0.1: "yaad se" tasks
        self.loop.replays = self.replays
        self.phone = PhoneApprover(lambda: self.settings.phonebox_url)
        self.gate.phone = lambda what: self.phone.ask(what) if self.settings.phonebox_on else None
        self.instant.hooks["known_add"] = self._known_add
        self.instant.hooks["phone_mirror"] = self._phone_mirror
        self.briefed: set[str] = set()
        self.meet_timer = wx.Timer()
        self.meet_timer.Bind(wx.EVT_TIMER, lambda e: self._meet_tick())
        self.meet_timer.Start(60_000)
        self.vtyping = False
        if self.web:
            try:
                self.frame.Bind(wx.EVT_HOTKEY, lambda e: self.voice_type(), id=HK_VTYPE)
                self.frame.RegisterHotKey(HK_VTYPE, wx.MOD_CONTROL | wx.MOD_ALT, ord("V"))
            except Exception:  # noqa: BLE001 - another app owns Ctrl+Alt+V: the rest still works
                pass

    # ---------------------------------------------------------------- known topics
    def _known_add(self, g: dict) -> str:
        text, added = known.add(self.settings.known_topics, str(g.get("topic", "")))
        if not added:
            return "Yeh pehle se list mein hai (ya list bhar gayi hai). Settings > Apps & speed mein dekh lo."
        self.settings.known_topics = text
        return f"Theek hai, \"{known.parse(text)[-1]}\" ke basics ab nahi samjhaunga."

    # ---------------------------------------------------------------- scrcpy
    def _phone_mirror(self, g: dict) -> str:
        exe = find_scrcpy()
        if not exe:
            return ("Phone screen dikhane ke liye scrcpy chahiye (free, Apache-2.0). Install: winget install Genymobile.scrcpy, "
                    "phone pe USB debugging on karo, USB se jodo, phir dobara bolo.")
        try:
            subprocess.Popen([exe], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            return f"scrcpy nahi chala: {e}"
        return "Phone ki screen khol raha hoon (scrcpy). Phone pe USB debugging ka Allow tum dabana."

    # ---------------------------------------------------------------- meeting brief
    def _meet_tick(self):
        st = self.settings
        if self.shots_dir or st.meeting_brief_min <= 0 or not self.gauth.connected or self.update_quiet_reason():
            return

        def work():
            now = dt.datetime.now()
            try:
                evs = self.calendar.list(now, now + dt.timedelta(minutes=st.meeting_brief_min + 1), limit=5)
            except Exception:  # noqa: BLE001 - no network: try next minute
                return
            for e in meetbrief.due(evs, now, st.meeting_brief_min, self.briefed):
                self.briefed.add(e.id)
                mails = []
                tool = meetbrief.mail_tool(self.mcp)
                if tool:
                    t = self.mcp.get(tool)
                    if t is not None and t.read_only:
                        text, err = self.mcp.call(tool, {"query": e.title})
                        mails = [] if err else meetbrief.subjects(text)
                wx.CallAfter(self._show_meet, meetbrief.brief(e, now, mails))
        threading.Thread(target=work, name="meet-brief", daemon=True).start()

    def _show_meet(self, text: str):
        self.frame.add("agent", "🗓 " + text)
        if self.web:
            self.pill.show_answer(text, linger_ms=30000)

    # ---------------------------------------------------------------- voice typing
    def voice_type(self):
        """Ctrl+Alt+V: speak, and the words are typed where the cursor is (Gemini turns speech into text).
        Never into a password/OTP/PIN/card box."""
        if self.vtyping or not self.settings.voice_typing:
            return
        el = self.device.focused_element()
        if el is not None and (el.is_password or el.is_secret):
            self.pill.show_answer("Yahan voice typing nahi: yeh password/OTP wala box hai.", error=True)
            return
        if not self.settings.api_key("gemini"):
            self.pill.show_answer("Voice typing ke liye Settings mein Gemini key chahiye.", error=True)
            return
        self.vtyping = True
        self.pill.show_answer("🎙 Bolo… (chup hote hi type kar dunga)", linger_ms=8000)

        def work():
            from . import voice as V
            text, err = "", ""
            try:
                wav = V.Recorder().record(start_timeout_s=5.0)
                if wav:
                    text = self.gemini_voice.transcribe(V.pcm16_to_wav(wav)).strip()
            except Exception as e:  # noqa: BLE001
                err = str(e)[:120]
            wx.CallAfter(done, text, err)

        def done(text, err):
            self.vtyping = False
            if err or not text:
                self.pill.show_answer(err or "Kuch sunai nahi diya.", error=bool(err))
                return
            self.device.type_text(None, text, False)
            self.pill.show_answer("⌨ " + text[:120], linger_ms=4000)
        threading.Thread(target=work, name="voice-type", daemon=True).start()
