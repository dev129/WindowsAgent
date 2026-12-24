"""0.9 glue for gui.AgentApp (kept apart so gui.py stays readable): the HUD Home and corner orb,
plain answers (NVIDIA option B), weather + morning brief, Telegram-to-Friday, Voice ID setup and the
AI cursor. Windows + wx; the logic it calls is in ask.py, weather.py, telegram.py, voiceid.py."""
from __future__ import annotations

import datetime as dt
import threading
import time

import wx

from . import APP_NAME
from . import ask as AK
from . import extras as EX
from . import weather as WE
from .config import app_dir, protect, unprotect
from .llm import ApiError, Cancelled, GeminiClient, OllamaClient, OpenAICompatClient

STATE_WORDS = {"ready": "READY", "listening": "LISTENING", "thinking": "THINKING", "working": "WORKING",
               "speaking": "SPEAKING", "waiting": "NEEDS YOU", "done": "READY", "error": "PROBLEM"}


class App09:
    # Safe defaults: OnInit logs (e.g. "updated to 0.9") before init09() runs, and on_message,
    # home_line and _tick may be reached that early. A missing one crashed 0.9 right after an update
    # on the restart test (20 Dec); these keep every early call harmless.
    home_win = None
    orb_win = None
    asking = False
    asker = None
    tg_reply = None
    telegram = None
    cursor = None
    voiceid = None
    sampler = None
    weather = None
    weather_line = ""
    weather_at = 0.0
    _sys: dict = {}
    _sys_at = 0.0
    _home_mode = ""

    # ------------------------------------------------------------------ setup (called from OnInit)
    def init09(self):
        from .sysstats import Sampler
        from . import voiceid as VI
        self.home_win = None
        self.orb_win = None
        self.sampler = Sampler()
        self._sys = {}
        self._sys_at = 0.0
        self._home_mode = ""
        self.asker = None
        self.asking = False
        self.tg_reply = None  # answers the paired Telegram chat for the current request
        self.weather = WE.WeatherService(lambda: self.settings.weather_city, AK.http_get)
        self.weather_line = ""
        self.weather_at = 0.0
        self.voiceid = VI.VoiceId(app_dir(), VI.VoicePrint(app_dir(), protect, unprotect),
                                  lambda: self.settings.voiceid_strict)
        self.voice.voice_check = self._voice_check
        self.voice.audio_dir = str(app_dir())
        self.cursor = None
        if self.web:
            from .cursor import AiCursor
            self.cursor = AiCursor()
            self.loop.cursor = lambda x, y, kind: wx.CallAfter(self.cursor.point, x, y, kind)
        self.loop.mask_secrets = True
        self.telegram = None
        self.start_telegram()
        self.brief_timer = wx.Timer()
        self.brief_timer.Bind(wx.EVT_TIMER, lambda e: self._brief_tick())
        self.brief_timer.Start(60_000)
        wx.CallLater(20_000, self._brief_tick)

    # ------------------------------------------------------------------ Home (HUD)
    def open_home(self):
        if self.home_win:
            try:
                self.home_win.Show()
                self.home_win.Iconize(False)
                self.home_win.Raise()
                from . import winapi as W
                W.force_foreground(self.home_win.GetHandle())
                self.home_win.post({"type": "focus"})
                return
            except RuntimeError:
                self.home_win = None
        from .gui_web import HomeFrame
        w = self.home_win = HomeFrame(self)
        w.Bind(wx.EVT_WINDOW_DESTROY, lambda e: (self._home_gone(w) if e.GetWindow() is w else None, e.Skip()))
        w.Show()
        w.apply_look()
        from . import winapi as W
        W.force_foreground(w.GetHandle())
        self._refresh_weather_async()

    def _home_gone(self, w):
        if self.home_win is w:
            self.home_win = None
            if not self.shots_dir and not self.settings_win:
                self.hide_chat()

    def ui_mode(self) -> str:
        p = self.pill
        if getattr(p, "wait", None):
            return "waiting"
        if self.voice.listening.is_set():
            return "listening"
        if self.speaker.speaking.is_set():
            return "speaking"
        if self.loop.running:
            return "working"
        if self.asking:
            return "thinking"
        try:
            if p.IsShown() and getattr(p, "mode", "") in ("working", "thinking"):
                return p.mode  # the bar says Friday is busy (e.g. just before the task thread starts)
        except RuntimeError:
            pass
        return "ready"

    def home_state(self, full: bool = False) -> dict:
        st = self.settings
        mode = self.ui_mode()
        h = {"mode": mode, "state": STATE_WORDS.get(mode, "READY"), "sys": self._sys or None,
             "weather": self.weather_line,
             "brand": ("CALM MODE · " + ("ONLINE" if st.api_key("gemini") else "NO KEY")),
             "kv": self.home_kv()}
        if full:
            lines = []
            for r in reversed(self.history_rows()[:6]):
                lines.append(["user", r.get("text") or r.get("task") or ""])
                if r.get("reply"):
                    lines.append(["agent", r["reply"]])
            h["lines"] = [x for x in lines if x[1]]
        return h

    def home_kv(self) -> list[list[str]]:
        st = self.settings
        brain = f"Gemini · {st.model('gemini')}" if st.provider == "gemini" else st.provider_name
        rows = [["Brain", brain]]
        if st.plain_answers and st.api_key("nvidia"):
            rows.append(["Questions", "NVIDIA, then Gemini"])
        ears = (f'"{st.wake_phrases[0]}"' if st.voice_on else "wake word off")
        if st.voiceid_on and self.voiceid is not None and self.voiceid.ready():
            ears += " · Voice ID on"
        rows.append(["Ears", ears])
        if st.telegram_on:
            rows.append(["Telegram", "paired" if st.telegram_chat else "not paired"])
        if getattr(self.loop, "backup_used", ""):
            rows.append(["Backup", self.loop.backup_used])
        return rows

    def home_line(self, kind: str, text: str):
        if self.home_win:
            try:
                self.home_win.post({"type": "home_line", "k": kind, "t": text})
            except RuntimeError:
                self.home_win = None

    def tick09(self):
        """Every 400 ms from AgentApp._tick: keep the Home and the orb in step with what Friday does."""
        if self.sampler is None:
            return  # init09() hasn't run yet
        mode = self.ui_mode()
        now = time.monotonic()
        home = None
        if self.home_win:
            try:
                home = self.home_win if self.home_win.IsShown() and not self.home_win.IsIconized() else None
            except RuntimeError:
                self.home_win = None
        if home and now - self._sys_at > 2.0:
            self._sys_at = now
            self._sys = self.sampler.sample(lambda: self.system_battery())
            home.post({"type": "home", "home": self.home_state()})
            self._home_mode = mode
        elif home and mode != self._home_mode:
            self._home_mode = mode
            home.post({"type": "home", "home": {"mode": mode, "state": STATE_WORDS.get(mode, "READY")}})
        self._orb(mode)

    def system_battery(self):
        from . import winapi as W
        try:
            return W.battery()
        except Exception:
            return None

    # ------------------------------------------------------------------ corner orb
    def _orb(self, mode: str):
        want = self.web and self.settings.mini_orb and not self.home_visible()
        busy = mode not in ("ready",)
        if not want:
            if self.orb_win:
                try:
                    self.orb_win.Hide()
                except RuntimeError:
                    self.orb_win = None
            return
        if self.orb_win is None:
            from .gui_web import OrbFrame
            self.orb_win = OrbFrame(self)
        o = self.orb_win
        if busy:
            self._orb_idle_since = None
            text = self.pill.text if mode == "working" else (self.pill.answer or "")
            o.set(mode, text or "")
            if not o.IsShown():
                o.show_quiet()
        else:
            since = getattr(self, "_orb_idle_since", None) or time.monotonic()
            self._orb_idle_since = since
            o.set("ready", self.pill.answer or "")
            if o.IsShown() and time.monotonic() - since > 6:
                o.Hide()

    def home_visible(self) -> bool:
        try:
            return bool(self.home_win and self.home_win.IsShown() and not self.home_win.IsIconized())
        except RuntimeError:
            return False

    # ------------------------------------------------------------------ plain answers (NVIDIA option B)
    def make_asker(self) -> AK.Asker:
        st = self.settings
        nv = None
        if st.plain_answers and st.api_key("nvidia"):
            nv = OpenAICompatClient("NVIDIA", lambda: st.nvidia_url, lambda: st.api_key("nvidia"), lambda: st.nvidia_model,
                                    timeout=float(st.call_limit_s))  # 1.0.1: no 2-minute waits
        g = GeminiClient(lambda: st.api_key("gemini"), lambda: st.model("gemini"), lambda: "minimal",
                         deadline=lambda: float(st.call_limit_s))

        def limited_post(model, key, req):  # 1.0.1: the time limit for answers with Google Search too
            return g._post_within(model, key, req, time.monotonic() + float(st.call_limit_s))
        grounded = AK.gemini_grounded(limited_post, lambda: st.model("gemini"), lambda: st.api_key("gemini")) \
            if st.api_key("gemini") else None
        oll = None
        if st.backup_chain:
            try:
                if OllamaClient.installed_models(st.ollama_url):
                    oll = OllamaClient(lambda: st.ollama_url, lambda: st.model("ollama"), lambda: st.num_ctx)
            except Exception:
                oll = None
        today = dt.datetime.now().strftime("%a %d %b %Y, %H:%M")
        return AK.Asker(nv, grounded, oll, st.reply_language, st.custom_instructions, today=today)

    def wants_plain(self, text: str) -> bool:
        return bool(self.settings.plain_answers and AK.is_plain_question(text))

    def start_ask(self, text: str):
        spoken = self.last_spoken
        self.hist_id = self.history.add(text, "voice" if spoken else "bar", "…")
        self._history_changed()
        self.asking = True
        if self.web:
            self.pill.task(AK.strip_force(text))
            self.pill.mode = "thinking"
            self.pill.text = "Soch raha hoon…"
            self.pill._push()

        def work():
            try:
                self.asker = self.make_asker()
                a = self.asker.answer(text)
                out, err = AK.format_answer(a), False
                if a.notes:
                    self.note_recent("system", "Plain answer: " + "; ".join(a.notes))
                by = a.by
            except Cancelled:
                out, err, by = "Theek hai, rok diya.", True, ""
            except ApiError as e:
                out, err, by = str(e), True, ""
            except Exception as e:  # noqa: BLE001
                out, err, by = f"Jawab nahi mil paaya ({type(e).__name__}).", True, ""
            wx.CallAfter(self._ask_done, text, out, err, by)
        threading.Thread(target=work, name="ask", daemon=True).start()

    def _ask_done(self, text: str, out: str, err: bool, by: str):
        self.asking = False
        self.asker = None
        if self.hist_id is not None:
            self.history.update(self.hist_id, reply=out)
            self.hist_id = None
            self._history_changed()
        self.frame.add("error" if err else "agent", out)  # pill + Home transcript
        if by and not err:
            self.home_line("system", f"(jawab: {by})")
        speak = out.split("\n\nSource:")[0]
        self.speaker.say(speak[:600])
        if self.web:
            self.pill.title = APP_NAME
            self.pill.show_answer(out, error=err)
        self.reply_remote(out)
        if self.last_spoken:
            self.last_spoken = False
            self.voice.follow_up()

    def stop_ask(self) -> bool:
        if self.asking and self.asker is not None:  # (class defaults keep this safe before init09)
            self.asker.cancel()
            return True
        return False

    # ------------------------------------------------------------------ quiet time for updates
    def update_quiet_reason(self) -> str:
        """Why an automatic update should wait now ('' = go ahead): a full-screen app in front, or a
        test/exam/interview on his Google Calendar within the next 30 minutes or under way."""
        from . import winapi as W
        from .weather import quiet_event
        try:
            if W.fullscreen_foreground():
                return "full-screen app"
        except Exception:
            pass
        if not self.gauth.connected:
            return ""
        now = dt.datetime.now()  # gcal gives naive local times
        cache = getattr(self, "_quiet_cache", None)
        if cache is None or (now - cache[0]).total_seconds() > 600:
            try:
                evs = [(e.title, e.start, e.end) for e in
                       self.calendar.list(now - dt.timedelta(hours=4), now + dt.timedelta(hours=2), limit=25)
                       if not e.all_day]  # GovTrack's all-day deadlines are not a test sitting
            except Exception:
                evs = []
            self._quiet_cache = cache = (now, evs)
        return quiet_event(cache[1], now)

    # ------------------------------------------------------------------ weather + morning brief
    def _refresh_weather_async(self, force: bool = False):
        if not force and time.monotonic() - self.weather_at < 20 * 60 and self.weather_line:
            return
        self.weather_at = time.monotonic()

        def work():
            try:
                line = self.weather.now().line()
            except Exception:
                line = ""
            def done():
                self.weather_line = line
                if self.home_win:
                    try:
                        self.home_win.post({"type": "home", "home": {"weather": line}})
                    except RuntimeError:
                        self.home_win = None
            wx.CallAfter(done)
        threading.Thread(target=work, name="weather", daemon=True).start()

    def weather_reply(self) -> str:
        if self.weather is None:
            return "Mausam abhi taiyaar nahi, ek second baad poochho."
        try:
            line = self.weather.now().line()
            self.weather_line, self.weather_at = line, time.monotonic()
            return line
        except WE.WeatherError as e:
            return str(e)
        except Exception as e:  # noqa: BLE001
            return f"Mausam nahi mil paaya ({type(e).__name__})."

    def brief_text(self) -> str:
        now = dt.datetime.now()
        weather = self.weather_reply()
        events = None
        note = "Google Calendar connect nahi hai (Settings > Google Calendar)."
        if self.gauth.connected:
            try:
                from .gcal import day_range
                events = [e.line() for e in self.calendar.list(*day_range(now.date()))]
            except Exception as e:  # noqa: BLE001
                events, note = None, f"Calendar padh nahi paaya ({type(e).__name__})."
        rem = []
        try:
            for r in self.reminder_store.pending():
                when = dt.datetime.fromisoformat(r["when"])
                if when.date() == now.date():
                    rem.append(f"{when:%I:%M %p} {r.get('text', '')}".lstrip("0"))
        except Exception:
            pass
        return WE.brief_text(now, self.settings.user_name, weather, events, note, rem)

    def morning_brief(self, manual: bool = False):
        def work():
            text = self.brief_text()
            wx.CallAfter(done, text)

        def done(text):
            self.frame.add("agent", "☀ " + text)
            if self.web:
                self.pill.show_answer(text, linger_ms=20000)
            if self.settings.brief_speak or manual:
                self.speaker.say(text.replace("\n", " "))
            if not manual:
                self.reply_remote("☀ " + text, force=True)
        threading.Thread(target=work, name="brief", daemon=True).start()

    def _brief_tick(self):
        st = self.settings
        now = dt.datetime.now()
        if self.shots_dir or not WE.valid_time(st.brief_time):
            return
        if WE.brief_due(now, WE.valid_time(st.brief_time), st.brief_last) and not self.loop.running \
                and not self.update_quiet_reason():  # no talking during a test or a full-screen app
            st.brief_last = now.date().isoformat()
            self.morning_brief()

    # ------------------------------------------------------------------ Telegram
    def start_telegram(self):
        from . import telegram as TG
        if self.telegram is not None:
            self.telegram.stop()
            self.telegram = None
        st = self.settings
        if not st.telegram_on or not st.api_key("telegram"):
            return

        def transcribe(data: bytes) -> str:
            return self.gemini_voice.transcribe(data, mime="audio/ogg")

        def set_paired(chat: int):
            st.telegram_chat = chat
        b = TG.TelegramBridge(lambda: st.api_key("telegram"), lambda: st.telegram_chat, set_paired,
                              on_text=lambda t, reply: wx.CallAfter(self.remote_submit, t, reply),
                              on_stop=lambda: (wx.CallAfter(self.stop, "Stopped from Telegram"), "Rok raha hoon.")[1],
                              status=self.remote_status, transcribe=transcribe,
                              log=lambda k, t: wx.CallAfter(self.log, k, t))
        self.telegram = b
        b.start()

    def remote_status(self) -> str:
        if self.loop.running:
            return "Kaam chal raha hai: " + (self.last_task or "")[:200]
        if self.asking:
            return "Jawab dhundh raha hoon."
        if self.pill.wait:
            return "Laptop pe aapka jawab/Allow chahiye."
        return "Abhi kuch nahi chal raha."

    def remote_submit(self, text: str, reply):
        if self.loop.running or self.asking:
            reply("Ek kaam pehle se chal raha hai. /stop bhejo ya ruko.")
            return
        self.tg_reply = reply
        self.home_line("system", "📱 Telegram se: " + text)
        self.submit(text)

    def reply_remote(self, text: str, force: bool = False):
        r = self.tg_reply
        if r is None and force and self.telegram is not None and self.settings.telegram_chat:
            tg, chat = self.telegram, self.settings.telegram_chat

            def r(t):
                try:
                    tg.call(self.settings.api_key("telegram"), "sendMessage", {"chat_id": chat, "text": t[:3900]}, 30)
                except Exception:
                    pass
        if r is None:
            return
        self.tg_reply = None
        threading.Thread(target=r, args=(text,), name="tg-reply", daemon=True).start()

    def remote_wait_note(self, kind: str, message: str):
        """Allow / login / question while the task came from Telegram: only the laptop can answer."""
        r = self.tg_reply
        if r is None:
            return
        what = {"confirm": "Allow", "admin": "Allow + Windows admin prompt", "handoff": "aapka kaam (login/payment)",
                "ask": "aapka jawab"}.get(kind, "aap")
        threading.Thread(target=r, args=(f"⏸ Laptop pe {what} chahiye: {message[:300]}",), daemon=True).start()

    def telegram_pair(self, win) -> None:
        if self.telegram is None:
            self.start_telegram()
        if self.telegram is None:
            win.toast("Pehle Telegram on karo aur bot token daalo, phir Save.")
            return
        tg = self.telegram

        def work():
            try:
                name = tg.check()
                code = tg.pairing.start()
                msg = (f"Telegram mein @{name} kholo aur ye code bhejo: {code}\n(10 minute tak chalega; "
                       "jo chat ye code bhejegi sirf wahi Friday ko kaam de sakti hai.)")
            except Exception as e:  # noqa: BLE001
                msg = f"Bot se baat nahi ho payi: {e}"
            wx.CallAfter(lambda: (win.status("tg_status", msg), win.toast(msg.splitlines()[0])))
        threading.Thread(target=work, name="tg-pair", daemon=True).start()

    def telegram_status(self) -> str:
        st = self.settings
        if not st.api_key("telegram"):
            return "No bot token yet."
        if not st.telegram_on:
            return "Token saved; Telegram is off."
        if not st.telegram_chat:
            return "On, not paired yet: press Pair."
        err = self.telegram.last_error if self.telegram else ""
        return "Paired ✓" + (f" (last problem: {err})" if err else "")

    # ------------------------------------------------------------------ Voice ID
    def _voice_check(self):
        """VoiceController asks this when the wake listener starts: a check function, or None (off)."""
        if self.voiceid is None or not self.settings.voiceid_on or not self.voiceid.ready():
            return None
        from pathlib import Path

        def check(wav: str) -> bool:
            ok, score = self.voiceid.verify_wav(Path(wav))
            if not ok:
                wx.CallAfter(self.note_recent, "system", f"Voice ID: wake word ignored (score {score:.2f})")
            return ok
        return check

    def voiceid_status(self) -> str:
        if self.voiceid is None:
            return ""
        if not EX.installed(app_dir()):
            return "Not set up. Set up downloads ~56 MB once (numpy, onnxruntime, the voice model)."
        if not self.voiceid.store.exists():
            return "Downloaded. Press Set up to record your voice."
        s = self.voiceid.last_score
        return "Your voice print is saved ✓" + (f" · last check {s:.2f}" if s is not None else "") + \
            (f" · ignored {self.voiceid.rejected}" if self.voiceid.rejected else "")

    def voiceid_setup(self, win):
        """Download (once), then record three short clips of him saying anything."""
        def say(t):
            wx.CallAfter(lambda: (win.status("vid_status", t), win.toast(t.splitlines()[0])))

        def work():
            app = app_dir()
            try:
                if not EX.installed(app):
                    last = [0.0]

                    def prog(name, got, size):
                        if time.monotonic() - last[0] > 1.0:
                            last[0] = time.monotonic()
                            say(f"Downloading {name}: {got * 100 // max(1, size)}%")
                    EX.install(app, progress=prog)
                clips = []
                lines = ("Friday, aaj ka kaam batao.", "Friday, mera latest mail check karo.", "Friday, kal subah ka plan kya hai?")
                for i, line in enumerate(lines, 1):
                    say(f"Recording {i}/3 in 2 seconds. Bolo: \"{line}\"")
                    time.sleep(2.0)
                    say(f"🎙 Recording {i}/3… bolo: \"{line}\"")
                    clips.append(self._record_seconds(4.0))
                say("Voice print bana raha hoon…")
                self.voiceid.enroll(clips)
                self.settings.voiceid_on = True
                wx.CallAfter(self.voice.apply_settings, True)
                say("Voice ID ready ✓ Ab wake word sirf aapki awaaz pe chalega.")
            except Exception as e:  # noqa: BLE001
                say(f"Voice ID setup nahi hua: {type(e).__name__}: {e}")
        threading.Thread(target=work, name="voiceid", daemon=True).start()

    def _record_seconds(self, secs: float):
        EX.activate(app_dir())  # sounddevice's rec() needs numpy, which comes with the extras
        import numpy as np
        import sounddevice as sd
        data = sd.rec(int(secs * 16000), samplerate=16000, channels=1, dtype="float32")
        sd.wait()
        return np.asarray(data).reshape(-1)

    def voiceid_remove(self, win):
        self.voiceid.store.delete()
        self.settings.voiceid_on = False
        self.voice.apply_settings(restart=True)
        win.status("vid_status", self.voiceid_status())
        win.toast("Voice print deleted.")
