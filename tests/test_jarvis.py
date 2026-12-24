"""Tests for the 0.3.0 "jarvis-upgrade" features: instant commands, layouts, memory, reminders, skills,
voice helpers, interrupt watcher and the new agent-loop behaviour. Platform-independent."""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import struct
import sys
import threading
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from test_core import FakeDevice, ScriptedLLM, el, screen  # noqa: E402
from windowsagent import gate as G  # noqa: E402
from windowsagent import instant as I  # noqa: E402
from windowsagent import tools  # noqa: E402
from windowsagent.agent import AgentLoop  # noqa: E402
from windowsagent.config import Settings  # noqa: E402
from windowsagent.interrupt import InterruptWatcher  # noqa: E402
from windowsagent.layouts import WindowArranger, plan  # noqa: E402
from windowsagent.memory import MemoryStore  # noqa: E402
from windowsagent.reminders import ReminderService, ReminderStore, clean_text, parse_when  # noqa: E402
from windowsagent.skills import SkillLibrary  # noqa: E402
from windowsagent import voice as V  # noqa: E402

NOW = dt.datetime(2026, 12, 19, 21, 50)


# ---------------------------------------------------------------------- settings

def test_settings_new_fields_and_migration(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"model_gemini": "gemini-3.8-flash"}))
    s = Settings(tmp_path)
    assert s.model("gemini") == "gemini-helium"  # migrated once
    s.set_model("gemini", "gemini-3.8-flash")
    assert Settings(tmp_path).model("gemini") == "gemini-3.8-flash"  # a later choice is kept
    assert s.voice_on is True and s.voice_replies is True and s.reply_language == "hinglish"  # 0.7.0: wake word on by default
    assert s.checkpoint_steps == 15 and s.user_stop is True
    s.wake_phrases_text = "Hey Jarvis,  ok   jarvis, hey jarvis"
    assert s.wake_phrases == ["hey jarvis", "ok jarvis"]
    s.reply_language = "klingon"
    assert s.reply_language == "hinglish"
    s.checkpoint_steps = 999
    assert s.checkpoint_steps == 150
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert Settings(fresh).model("gemini") == "gemini-helium"


# ---------------------------------------------------------------------- instant commands

@pytest.mark.parametrize("text,kind,args", [
    ("Hey Jarvis, volume badhao", "volume_up", {}),
    ("volume 40 kar do", "volume_set", {"level": 40}),
    ("set volume to 70%", "volume_set", {"level": 70}),
    ("awaaz kam karo", "volume_down", {}),
    ("mute karo", "mute", {}),
    ("gaana roko", "media", {"key": "playpause"}),
    ("agla gaana", "media", {"key": "nexttrack"}),
    ("pichla song", "media", {"key": "prevtrack"}),
    ("brightness 60 karo", "brightness", {"level": 60}),
    ("laptop lock karo", "lock", {}),
    ("time kya hua", "time", {}),
    ("what is the time?", "time", {}),
    ("aaj ki date kya hai", "date", {}),
    ("Chrome kholo", "open", {"name": "chrome"}),
    ("open notepad", "open", {"name": "notepad"}),
    ("neeche scroll karo", "scroll", {"direction": "down"}),
    ("upar jao", "scroll", {"direction": "up"}),
    ("thoda aur", "more", {"hint": ""}),
    ("Chrome aur Notepad side by side laga do", "layout", {"kind": "side_by_side", "names": ["chrome", "notepad"]}),
    ("tile chrome, notepad and paint", "layout", {"kind": "tile", "names": ["chrome", "notepad", "paint"]}),
    ("tile all windows", "layout", {"kind": "tile", "names": [], "all": True}),
    ("paint ko left side mein laga do", "layout", {"kind": "left", "names": ["paint"]}),
    ("swap karo", "swap", {}),
    ("pehle jaisa karo", "undo_layout", {}),
    ("yaad rakhna mujhe window seat pasand hai", "remember", {"note": "mujhe window seat pasand hai"}),
])
def test_instant_parse(text, kind, args):
    a = I.parse(text, NOW)
    assert a is not None, text
    assert a.kind == kind and a.args == args


@pytest.mark.parametrize("text", [
    "YouTube pe lofi chalao", "open youtube and play lofi", "Paint kholo aur usko left side mein laga do",
    "IRCTC pe 20 Dec ka train dekho", "yaad dila dena kuch", "mail likho rahul ko", "",
    "Chrome kholo aur gmail check karo",
])
def test_instant_parse_leaves_real_tasks_to_ai(text):
    assert I.parse(text, NOW) is None


def test_instant_reminder_parse():
    a = I.parse("7 baje yaad dila dena mummy ko call karna", NOW)
    assert a.kind == "reminder" and a.args["when"] == "2026-12-20T07:00:00"
    assert "mummy" in a.args["text"]
    a = I.parse("remind me in 10 minutes to drink water", NOW)
    assert a.args == {"when": "2026-12-19T22:00:00", "text": "drink water"}


class FakeSystem:
    def __init__(self, apps=("Notepad",), windows=()):
        self.calls = []
        self.apps = {a.lower(): a for a in apps}
        self.windows = list(windows)

    def media_key(self, key, times=1):
        self.calls.append(("key", key, times))
        return True

    def set_brightness(self, level):
        self.calls.append(("bright", level))
        return True

    def lock(self):
        self.calls.append(("lock",))
        return True

    def scroll(self, d):
        self.calls.append(("scroll", d))
        return True

    def find_app(self, name):
        n = self.apps.get(name.lower())
        return type("A", (), {"name": n})() if n else None

    def launch(self, app):
        self.calls.append(("launch", app.name))
        return True

    def open_url(self, url):
        self.calls.append(("url", url))
        return True

    def top_windows(self, n):
        return self.windows[:n]


def test_instant_runner(tmp_path):
    sysm = FakeSystem(apps=("Notepad", "Bitwarden"))
    mem = MemoryStore(tmp_path)
    rem = ReminderStore(tmp_path)
    r = I.InstantRunner(sysm, None, mem, rem, now=lambda: NOW)
    assert "40%" in r.run(I.parse("volume 40 kar do"))
    assert sysm.calls[-2:] == [("key", "volumedown", 50), ("key", "volumeup", 20)]
    assert "khol diya" in r.run(I.parse("notepad kholo"))
    assert sysm.calls[-1] == ("launch", "Notepad")
    assert "khud" in r.run(I.parse("bitwarden kholo"))  # credential app refused
    assert ("launch", "Bitwarden") not in sysm.calls
    assert r.run(I.parse("youtube kholo")) and sysm.calls[-1] == ("url", "https://www.youtube.com")
    assert r.run(I.parse("open netbanking.hdfcbank.com")).endswith("khud kholo.")
    assert r.run(I.parse("zoomzoom kholo")) is None  # unknown app -> AI loop
    assert r.run(I.parse("thoda aur")) is None  # nothing to repeat yet
    r.run(I.parse("neeche scroll karo"))
    assert r.run(I.parse("thoda aur")) == "Thoda aur." and sysm.calls[-1] == ("scroll", "down")
    assert r.run(I.parse("time kya hua")) == "Abhi 9:50 PM hue hain."
    assert "save nahi" in r.run(I.parse("yaad rakhna mera upi pin 4321 hai"))
    assert mem.notes() == []
    assert "kal 7:00 AM" in r.run(I.parse("7 baje yaad dila dena mummy ko call karna", NOW))
    assert len(rem.pending()) == 1


# ---------------------------------------------------------------------- layouts

def test_layout_geometry():
    work = (0, 0, 1920, 1040)
    assert plan("side_by_side", 2, work) == [(0, 0, 960, 1040), (960, 0, 960, 1040)]
    assert plan("tile", 3, work) == [(0, 0, 640, 1040), (640, 0, 640, 1040), (1280, 0, 640, 1040)]
    assert plan("tile", 4, work)[3] == (960, 520, 960, 520)
    assert plan("right", 1, work) == [(960, 0, 960, 1040)]
    assert plan("maximize", 1, (10, 20, 110, 220)) == [(10, 20, 100, 200)]
    with pytest.raises(ValueError):
        plan("tile", 5, work)


class FakeLayoutBackend:
    def __init__(self):
        self.wins = [(1, "Inbox - Google Chrome", "chrome.exe"), (2, "notes.txt - Notepad", "notepad.exe"),
                     (3, "Bitwarden", "bitwarden.exe"), (4, "Untitled - Paint", "mspaint.exe")]
        self.rects = {1: (0, 0, 800, 600), 2: (100, 100, 700, 500), 3: (0, 0, 10, 10), 4: (5, 5, 50, 50)}
        self.maxed = {4}
        self.placed = []

    def windows(self):
        return list(self.wins)

    def work_area(self, h):
        return (0, 0, 1920, 1040)

    def get_rect(self, h):
        return self.rects[h]

    def is_maximized(self, h):
        return h in self.maxed

    def place(self, h, l, t, w, hh):
        self.placed.append((h, l, t, w, hh))
        self.rects[h] = (l, t, l + w, t + hh)
        self.maxed.discard(h)
        return True

    def maximize(self, h):
        self.placed.append((h, "max"))
        self.maxed.add(h)
        return True


def test_arranger_side_by_side_swap_undo():
    b = FakeLayoutBackend()
    a = WindowArranger(b)
    assert "side by side" in a.arrange(["chrome", "notepad"], "side_by_side")
    assert b.placed[-2:] == [(1, 0, 0, 960, 1040), (2, 960, 0, 960, 1040)]
    a.swap()
    assert b.placed[-2:] == [(2, 0, 0, 960, 1040), (1, 960, 0, 960, 1040)]
    assert a.undo() == "Pehle jaisa kar diya."
    assert b.rects[1] == (0, 0, 960, 1040)  # undo of the swap only: chrome back on the left
    a.undo()
    assert b.rects[1] == (0, 0, 800, 600) and b.rects[2] == (100, 100, 700, 500)
    assert "Undo karne" in a.undo()


def test_arranger_missing_and_hard_windows():
    b = FakeLayoutBackend()
    a = WindowArranger(b)
    msg = a.arrange(["chrome", "excel"], "side_by_side")
    assert "excel" in msg and b.placed == []
    msg = a.arrange(["chrome", "bitwarden"], "side_by_side")  # password manager never moved
    assert "bitwarden" in msg and b.placed == []
    a.arrange(["paint"], "left")
    a.undo()
    assert (4, "max") in b.placed  # was maximized before: restored maximized


# ---------------------------------------------------------------------- memory

def test_memory(tmp_path):
    m = MemoryStore(tmp_path)
    assert m.add("mujhe aisle seat pasand hai")[0]
    assert m.add("Mujhe aisle seat pasand hai")[1] == "Ye pehle se yaad hai."
    for secret in ("mera gmail password abc123", "OTP 482913", "card 4111 1111 1111 1111", "UPI PIN 1234",
                   "account number 1234567890"):
        ok, _ = m.add(secret)
        assert not ok, secret
    m.add("ghar Udaipur mein hai")
    m.log_request("Chrome kholo")
    m.log_request("OTP 482913 daal do")
    m.log_request("current task")
    m2 = MemoryStore(tmp_path)  # persisted
    assert m2.notes() == ["ghar Udaipur mein hai", "mujhe aisle seat pasand hai"]
    block = m2.prompt_block()
    assert "aisle seat" in block and "482913" not in block and "Chrome kholo" in block and "current task" not in block
    assert m2.forget("aisle") == 1 and m2.notes() == ["ghar Udaipur mein hai"]


# ---------------------------------------------------------------------- reminders

@pytest.mark.parametrize("text,when", [
    ("7 baje mummy ko call", dt.datetime(2026, 12, 20, 7, 0)),
    ("in 10 minutes chai", dt.datetime(2026, 12, 19, 22, 0)),
    ("30 minute baad chai", dt.datetime(2026, 12, 19, 22, 20)),
    ("2 ghante baad", dt.datetime(2026, 12, 19, 23, 50)),
    ("kal subah 6:30 baje gym", dt.datetime(2026, 12, 20, 6, 30)),
    ("at 11 pm sona", dt.datetime(2026, 12, 19, 23, 0)),
    ("raat 1 baje alarm", dt.datetime(2026, 12, 20, 1, 0)),
    ("dopahar 2 baje lunch", dt.datetime(2026, 12, 20, 14, 0)),
    ("19:45 news", dt.datetime(2026, 12, 20, 19, 45)),
    ("kal 9 baje dentist", dt.datetime(2026, 12, 20, 9, 0)),
])
def test_parse_when(text, when):
    r = parse_when(text, NOW)
    assert r is not None and r[0] == when, (text, r)


@pytest.mark.parametrize("text", ["2 files open karo", "kal 2", "25 baje", "aaj kuch karna hai", "0 minute baad"])
def test_parse_when_none(text):
    assert parse_when(text, NOW) is None


def test_clean_text():
    t = "7 baje mujhe mummy ko call karna yaad dila dena"
    r = parse_when(t, NOW)
    assert clean_text(t, r[1]).startswith("mummy ko call")
    t2 = "remind me in 10 minutes to drink water"
    assert clean_text(t2, parse_when(t2, NOW)[1]) == "drink water"


def test_reminder_service(tmp_path):
    clock = [NOW]
    st = ReminderStore(tmp_path)
    st.add("chai", NOW + dt.timedelta(minutes=5))
    st.add("old one", NOW - dt.timedelta(hours=20))
    st.add("missed one", NOW - dt.timedelta(hours=1))
    fired = []
    svc = ReminderService(st, fired.append, now=lambda: clock[0])
    svc.tick()
    assert [f["text"] for f in fired] == ["missed one"] and fired[0]["missed"]
    clock[0] = NOW + dt.timedelta(minutes=6)
    svc.tick()
    assert [f["text"] for f in fired] == ["missed one", "chai"]
    assert ReminderStore(tmp_path).pending() == []  # persisted as done
    svc.tick()
    assert len(fired) == 2


# ---------------------------------------------------------------------- skills

def test_skills(tmp_path):
    lib = SkillLibrary(tmp_path / "skills")
    assert {"youtube-play", "web-search", "irctc-train-search", "whatsapp-message"} <= {s.name for s in lib.skills}
    assert lib.match("YouTube pe arijit ke songs chalao")[0].name == "youtube-play"
    assert lib.match("IRCTC pe Jaipur se Udaipur train dekho")[0].name == "irctc-train-search"
    assert lib.match("xyz") == []
    d = tmp_path / "skills" / "youtube-play"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: youtube-play\ndescription: my youtube way\n---\nuse YouTube Music\n")
    (tmp_path / "skills" / "broken").mkdir()
    (tmp_path / "skills" / "broken" / "SKILL.md").write_text("no front matter")
    lib.reload()
    yt = [s for s in lib.skills if s.name == "youtube-play"][0]
    assert yt.source == "user" and "YouTube Music" in yt.body
    assert "Skill notes" in lib.prompt_block("youtube pe song chalao")


# ---------------------------------------------------------------------- voice helpers

def _tone(ms, amp, rate=16000):
    n = rate * ms // 1000
    return b"".join(struct.pack("<h", amp if (i // 20) % 2 else -amp) for i in range(n))


def test_wav_and_rms():
    pcm = _tone(100, 1000)
    w = V.pcm16_to_wav(pcm)
    with wave.open(io.BytesIO(w)) as r:
        assert r.getframerate() == 16000 and r.getnchannels() == 1 and r.readframes(10 ** 6) == pcm
    assert abs(V.rms(_tone(30, 1000)) - 1000) < 1
    assert V.rms(b"") == 0


def test_endpointer():
    frame = lambda amp: _tone(30, amp)  # noqa: E731
    ep = V.Endpointer()
    states = [ep.feed(frame(50)) for _ in range(10)]
    assert set(states) == {"wait"}
    states = [ep.feed(frame(3000)) for _ in range(20)]
    assert states[-1] == "speech"
    states = [ep.feed(frame(50)) for _ in range(30)]
    assert "done" in states
    ep2 = V.Endpointer(start_timeout_s=0.3)
    assert [ep2.feed(frame(50)) for _ in range(10)][-1] == "timeout"
    ep3 = V.Endpointer(max_s=0.6)
    assert [ep3.feed(frame(3000)) for _ in range(20)][-1] == "max"


def test_gemini_transcribe_and_tts():
    seen = []

    def post(url, key, body):
        seen.append((url, key, body))
        if url.endswith("gemini-helium:generateContent"):
            if "thinkingConfig" in body["generationConfig"] and len(seen) <= 2:  # 1.0.1: minimal, then low
                return 400, json.dumps({"error": {"message": "thinking level not supported"}})
            return 200, json.dumps({"candidates": [{"content": {"parts": [
                {"text": "hidden", "thought": True}, {"text": ' "Chrome kholo, OTP 482913" '}]}}]})
        pcm = b"\x01\x00" * 2400
        return 200, json.dumps({"candidates": [{"content": {"parts": [{"inlineData": {
            "mimeType": "audio/L16;codec=pcm;rate=24000", "data": base64.b64encode(pcm).decode()}}]}}]})

    gv = V.GeminiVoice(lambda: "k", lambda: "gemini-helium", lambda: "gemini-3.8-flash-lite-tts", lambda: "Kore", post=post)
    out = gv.transcribe(V.pcm16_to_wav(_tone(300, 2000)))
    assert out == "Chrome kholo, OTP ••••"
    body = seen[-1][2]
    assert body["contents"][0]["parts"][1]["inlineData"]["mimeType"] == "audio/wav"
    assert "thinkingConfig" not in body["generationConfig"] and gv.no_thinking
    wav = gv.tts("Notepad khol diya")
    with wave.open(io.BytesIO(wav)) as r:
        assert r.getframerate() == 24000 and r.getnframes() == 2400
    tb = seen[-1][2]["generationConfig"]
    assert tb["responseModalities"] == ["AUDIO"]
    assert tb["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Kore"


def test_gemini_voice_errors_and_none():
    gv = V.GeminiVoice(lambda: "k", lambda: "m", lambda: "t", lambda: "v",
                       post=lambda u, k, b: (429, json.dumps({"error": {"message": "quota"}})))
    with pytest.raises(V.VoiceError, match="quota"):
        gv.transcribe(b"x")
    gv2 = V.GeminiVoice(lambda: "k", lambda: "m", lambda: "t", lambda: "v",
                        post=lambda u, k, b: (200, json.dumps({"candidates": [{"content": {"parts": [{"text": "<none>"}]}}]})))
    assert gv2.transcribe(b"x") == ""
    with pytest.raises(V.VoiceError):
        V.GeminiVoice(lambda: None, lambda: "m", lambda: "t", lambda: "v").transcribe(b"x")
    riff = V.pcm16_to_wav(b"\x00\x00" * 10)
    assert V.audio_from_response({"candidates": [{"content": {"parts": [
        {"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(riff).decode()}}]}}]}) == riff


def test_speakable_and_hinglish():
    assert "4111" not in V.speakable("Card 4111 1111 1111 1111 ✅ **done** https://x.com/a")
    assert "link" in V.speakable("see https://x.com/a")
    assert len(V.speakable("Ye ek lamba jawab hai. " * 40)) <= 352
    assert V.is_hinglish("Notepad khol diya, aur kuch karna hai?")
    assert not V.is_hinglish("Opened Notepad for you.")


def test_speaker_falls_back_to_windows_voice():
    played, said, logs = [], [], []

    class BadTTS:
        def tts(self, t):
            raise V.VoiceError("quota")

    sp = V.Speaker(BadTTS(), lambda: True, play_wav=played.append, sapi_say=said.append, log=logs.append)
    assert sp.speak_now("Theek hai") == "windows"
    assert said == ["Theek hai"] and played == [] and len(logs) == 1

    class GoodTTS:
        def tts(self, t):
            return b"RIFFxxxx"

    sp2 = V.Speaker(GoodTTS(), lambda: True, play_wav=played.append, sapi_say=said.append)
    assert sp2.speak_now("Ho gaya") == "gemini" and played == [b"RIFFxxxx"]


# ---------------------------------------------------------------------- interrupt watcher

def test_interrupt_watcher():
    t = [0.0]
    esc = [False]
    pos = [(100, 100)]
    w = InterruptWatcher(lambda: esc[0], lambda: pos[0], clock=lambda: t[0])

    def at(sec, e=None, p=None):
        t[0] = sec
        if e is not None:
            esc[0] = e
        if p is not None:
            pos[0] = p
        w.step()

    w.step()
    assert w.triggered() is None  # not armed
    w.arm()
    at(1.0, e=True); at(1.1, e=False); at(1.2, e=True)  # noqa: E702
    assert "Esc" in w.triggered()

    w.arm()
    at(3.0, e=False)
    w.note_own_input()
    at(3.1, e=True); at(3.2, e=False)  # noqa: E702
    w.note_own_input()
    at(3.3, e=True); at(3.4, e=False)  # noqa: E702
    assert w.triggered() is None  # the agent's own Esc presses
    w.note_own_input(500, 500)
    at(3.5, p=(500, 500))
    at(5.0, p=(510, 505))
    assert w.triggered() is None  # small jitter
    at(5.1, p=(600, 500))
    assert "mouse" in w.triggered()
    w.disarm()
    t[0] = 8.0
    w.arm()
    at(8.2, p=(900, 900))  # within grace after arming -> becomes the anchor
    at(9.0, p=(905, 900))
    assert w.triggered() is None


# ---------------------------------------------------------------------- agent loop

def _loop(tmp_path, calls, answers=(), **extras):
    answers = list(answers)
    waits = []
    gate = G.UserGate()

    def on_wait(kind, msg, soft):
        waits.append((kind, msg))
        a = answers.pop(0) if answers else G.STOP
        threading.Timer(0.01, lambda: gate.press(a)).start()

    gate.on_wait = on_wait
    s = Settings(tmp_path)
    s.set_api_key("claude", "sk-test")
    s.provider = "claude"
    dev = FakeDevice([screen(el(1, "Button", "Save"), el(2, "Edit", "Text", editable=True))])
    llm = ScriptedLLM(calls)
    logs = []
    loop = AgentLoop(s, dev, gate, log=lambda k, t: logs.append((k, t)), status=lambda x: None,
                     clients={"claude": llm, "gemini": llm}, sleep=lambda x: None, now=lambda: NOW, **extras)
    return s, loop, dev, llm, logs, waits


def test_agent_new_tools_and_context(tmp_path):
    mem = MemoryStore(tmp_path)
    mem.add("mujhe dark mode pasand hai")
    rem = ReminderStore(tmp_path)
    b = FakeLayoutBackend()
    calls = [("remember", {"note": "Rahul ka number save hai"}),
             ("remember", {"note": "gmail password hunter2"}),
             ("set_reminder", {"text": "chai", "when": "2026-12-19T22:30"}),
             ("set_reminder", {"text": "past", "when": "2026-12-19T08:00"}),
             ("arrange_windows", {"apps": "chrome, notepad", "layout": "side_by_side"}),
             ("forget", {"text": "dark mode"}),
             ("finish", {"summary": "Ho gaya", "success": True})]
    s, loop, dev, llm, logs, waits = _loop(tmp_path, calls, memory=mem, reminder_store=rem,
                                           arranger=WindowArranger(b), skills=SkillLibrary(tmp_path / "sk"))
    loop.running = True
    loop.run_task("youtube pe gaana chalao", from_current=False)
    first = json.dumps(llm.bodies[0])
    assert "dark mode pasand" in first and "youtube-play" in first  # memory + skill context
    assert llm.bodies[0]["system"][1]["text"] == tools.language_rule("hinglish")
    results = [m for m in llm.bodies[-1]["messages"] if m["role"] == "user"][1:]
    texts = [r["content"][0]["content"][0]["text"] for r in results]
    assert texts[0].startswith("Yaad rakh liya")
    assert "save nahi" in texts[1]
    assert texts[2].startswith("Reminder set for Sat 19 Dec 22:30")
    assert "already passed" in texts[3]
    assert "side by side" in texts[4]
    assert texts[5] == "Deleted 1 note(s)."
    assert mem.notes() == ["Rahul ka number save hai"]
    assert [r["text"] for r in rem.pending()] == ["chai"]
    assert ("agent", "✅ Ho gaya") in logs


def test_agent_checkpoint(tmp_path):
    calls = [("read_screen", {})] * 5 + [("finish", {"summary": "done", "success": True})]
    s, loop, dev, llm, logs, waits = _loop(tmp_path, calls, answers=[G.ALLOW, G.DENY])
    s.checkpoint_steps = 2
    loop.running = True
    loop.run_task("kuch lamba kaam", from_current=False)
    assert [w[0] for w in waits] == ["confirm", "confirm"]
    assert "Aage badhu" in waits[0][1]
    assert any("ruk gaya" in t for k, t in logs)
    assert len(llm.bodies) == 4  # stopped before step 5


def test_agent_stops_on_user_interrupt(tmp_path):
    t = [0.0]
    pos = [(0, 0)]
    w = InterruptWatcher(lambda: False, lambda: pos[0], clock=lambda: t[0])

    class Moving(ScriptedLLM):
        def create_message(self, body):
            if not w._acted:
                w.note_own_input(*pos[0])  # Friday clicked something on an earlier step
            t[0] += 2
            pos[0] = (pos[0][0] + 300, 0)  # then the user grabs the mouse while the model thinks
            w.step()
            return super().create_message(body)

    s, loop, dev, llm, logs, waits = _loop(tmp_path, [], interrupt=w)
    loop.clients = {"claude": Moving([("read_screen", {})] * 3), "gemini": llm}
    loop.running = True
    loop.run_task("x", from_current=False)
    assert any("moved the mouse" in t_ for k, t_ in logs)
    assert "moved the mouse" in loop.last_reason  # 0.7.2: the bar shows this, not a bare "Ruk gaya"
    assert w._armed is False


def test_mouse_move_before_rovy_acts_does_not_stop():
    """0.7.2: typing in the bar and then moving the mouse while Friday is still thinking is fine."""
    t = [0.0]
    pos = [(0, 0)]
    w = InterruptWatcher(lambda: False, lambda: pos[0], clock=lambda: t[0])
    w.arm()
    t[0] = 2.0
    pos[0] = (800, 400)
    w.step()
    assert w.triggered() is None
    w.note_own_input(800, 400)  # now Friday clicks
    t[0] = 3.0
    w.step()
    pos[0] = (100, 100)
    t[0] = 4.0
    w.step()
    assert "mouse" in w.triggered()
