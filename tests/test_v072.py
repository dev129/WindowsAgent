"""Friday 0.7.2: the real reason instead of a bare "Ruk gaya", crash records, the check-up, Gmail skill."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_jarvis import ScriptedLLM, _loop  # noqa: E402
from windowsagent import VERSION  # noqa: E402
from windowsagent import diagnose as D  # noqa: E402
from windowsagent import webui  # noqa: E402
from windowsagent.llm import ApiError  # noqa: E402
from windowsagent.skills import SkillLibrary  # noqa: E402

FAKE_KEY = "AIza" + "X" * 35  # not a real key


def test_version():
    assert tuple(map(int, VERSION.split("."))) >= (0, 7, 2)


# ------------------------------------------------------------------ "Ruk gaya" shows why

def test_end_text_shows_reason():
    assert webui.end_text("Done, 3 mails", True) == "Done, 3 mails"
    assert webui.end_text("", True) == "Ho gaya."
    t = webui.end_text("", False, "Stopped: you moved the mouse, so I let go.")
    assert t.startswith("Ruk gaya: ") and "moved the mouse" in t
    assert "Diagnose" in webui.end_text("", False, "")


class Raising(ScriptedLLM):
    def __init__(self, exc):
        super().__init__([])
        self.exc = exc

    def create_message(self, body):
        raise self.exc


def test_agent_keeps_reason_for_api_errors(tmp_path):
    s, loop, dev, llm, logs, waits = _loop(tmp_path, [])
    loop.clients = {"claude": Raising(ApiError(429, "RESOURCE_EXHAUSTED", "quota")), "gemini": llm}
    loop.running = True
    loop.run_task("mail check karo", from_current=False)
    assert "429" in loop.last_reason and "limit" in loop.last_reason
    assert ("error", loop.last_reason) in logs


def test_agent_keeps_reason_for_crash_and_writes_errors_log(tmp_path):
    seen = []
    s, loop, dev, llm, logs, waits = _loop(tmp_path, [])
    loop.on_error = lambda where, text: seen.append((where, text))
    loop.clients = {"claude": Raising(RuntimeError("boom")), "gemini": llm}
    loop.running = True
    loop.run_task("x", from_current=False)
    assert loop.last_reason == "Error: RuntimeError: boom"
    assert seen and "RuntimeError" in seen[0][1]


def test_agent_reason_missing_key(tmp_path):
    s, loop, dev, llm, logs, waits = _loop(tmp_path, [])
    s.set_api_key("claude", None)
    loop.running = True
    loop.run_task("x", from_current=False)
    assert "API key" in loop.last_reason


# ------------------------------------------------------------------ masking

def test_mask_hides_secrets_keeps_words():
    t = (f"key={FAKE_KEY} sk-ant-abcdefghijklmnopqrstu ya29.a0AfB_byabc token: abcdefghijkl "
         "Bearer abc.def.ghi GOCSPX-abcdEFGH password=hunter2222")
    m = D.mask(t)
    for bad in (FAKE_KEY, "sk-ant-abcdefghijklmnopqrstu", "ya29.a0AfB_byabc", "abcdefghijkl", "abc.def.ghi",
                "GOCSPX-abcdEFGH", "hunter2222"):
        assert bad not in m
    assert D.mask("Gemini key: saved and working") == "Gemini key: saved and working"


# ------------------------------------------------------------------ crash records

def test_run_flag_cycle(tmp_path):
    assert D.mark_running(tmp_path, "0.7.2") == ""
    D.mark_task(tmp_path, f"mail check karo {FAKE_KEY}")
    # Friday vanished: no clean exit. Next start says so, and errors.log has it.
    note = D.mark_running(tmp_path, "0.7.2")
    assert "closed without quitting" in note and "mail check karo" in note and FAKE_KEY not in note
    assert "Previous run ended suddenly" in (tmp_path / "errors.log").read_text("utf-8")
    D.mark_clean_exit(tmp_path)
    assert D.mark_running(tmp_path, "0.7.2") == ""


def test_thread_errors_written(tmp_path):
    old_hook, old_thook = sys.excepthook, threading.excepthook
    try:
        D.install_crash_logging(tmp_path, "0.7.2")
        th = threading.Thread(target=lambda: 1 / 0, name="agent")
        th.start()
        th.join()
        text = (tmp_path / "errors.log").read_text("utf-8")
        assert "thread 'agent'" in text and "ZeroDivisionError" in text
        assert "--- Friday 0.7.2 started" in (tmp_path / "crash-native.log").read_text("utf-8")
    finally:
        import faulthandler
        faulthandler.disable()
        sys.excepthook, threading.excepthook = old_hook, old_thook


def test_native_crash_seen(tmp_path):
    (tmp_path / "crash-native.log").write_text(
        "\n--- Friday 0.7.1 started 2026-12-20 11:00:00 ---\nWindows fatal exception: access violation\n\n"
        "Current thread 0x1 (most recent call first):\n  File \"uia.py\", line 160 in _snapshot\n"
        "\n--- Friday 0.7.2 started 2026-12-20 11:05:00 ---\n", "utf-8")
    t = D.native_crash_seen(tmp_path)
    assert "access violation" in t and "uia.py" in t


# ------------------------------------------------------------------ the check-up

def probe(code, body=""):
    return lambda: (code, body)


def test_gemini_checks():
    assert D.gemini_check(False, "m", None)[0].status == D.FAIL
    ok = D.gemini_check(True, "gemini-helium", probe(200, "{}"))
    assert all(c.status == D.OK for c in ok)
    bad = D.gemini_check(True, "m", probe(400, json.dumps({"error": {"message": "API key not valid", "status": "INVALID_ARGUMENT"}})))
    assert bad[0].status == D.FAIL and "aistudio" in bad[0].fix
    nf = D.gemini_check(True, "gemini-x", probe(404, json.dumps({"error": {"message": "models/gemini-x is not found"}})))
    assert nf[1].status == D.FAIL and "gemini-x" in nf[1].detail
    q = D.gemini_check(True, "m", probe(429, json.dumps({"error": {"message": "Quota exceeded"}})))
    assert q[1].name == "Gemini quota" and q[1].status == D.FAIL
    off = D.gemini_check(True, "m", probe(0, "timed out"))
    assert off[0].status == D.FAIL and "internet" in off[0].fix.lower()


def test_gemini_probe_sends_key_in_header_only():
    sent = {}

    def get(url, headers, data):
        sent.update(url=url, headers=headers, data=data)
        return 200, "{}"
    D.gemini_probe(FAKE_KEY, "gemini-helium", get=get)
    assert FAKE_KEY not in sent["url"] and sent["headers"]["x-goog-api-key"] == FAKE_KEY
    assert b"maxOutputTokens" in sent["data"]


def test_run_and_report(tmp_path):
    (tmp_path / "webui-error.log").write_text(f"Traceback\nValueError: bad {FAKE_KEY}\n", "utf-8")
    env = D.Env(version="0.7.2", windows="Windows 10", provider="gemini", key_present=True, model="gemini-helium",
                gemini=probe(429, json.dumps({"error": {"message": "Quota exceeded"}})), internet=probe(204),
                calendar="connected", calendar_token=lambda: "invalid_grant", mcp_file=False, mic="off",
                screen_read=True, folder=tmp_path, last_task="mail check karo",
                last_reason="Stopped: you moved the mouse, so I let go.",
                recent=[f"11:02 error: Gemini API error 429 key={FAKE_KEY}"],
                previous_run="Friday 0.7.1 closed without quitting (started 11:00)")
    checks = D.run(env)
    names = {c.name: c for c in checks}
    assert names["Internet"].status == D.OK
    assert names["Gemini quota"].status == D.FAIL
    assert names["Google Calendar"].status == D.FAIL
    assert "without MCP" in names["MCP tools"].detail
    assert names["Microphone"].status == D.FAIL
    assert "moved the mouse" in names["Last task"].detail
    assert names["Last run"].status == D.FAIL
    text = D.report(env, checks)
    assert text.startswith("Friday check-up")
    assert FAKE_KEY not in text
    assert "webui-error.log" in text and "ValueError" in text
    assert "never in this report" in text


def test_run_all_good(tmp_path):
    env = D.Env(version="0.7.2", key_present=True, model="m", gemini=probe(200, "{}"), internet=probe(204),
                calendar="none", mcp_file=True, mcp=[("files", True, "", 11)], node="v22.11.0", mic="on",
                wake_phrases="hi rovy", folder=tmp_path)
    checks = D.run(env)
    assert not [c for c in checks if c.status in (D.FAIL, D.WARN)]
    assert "All good" in D.report(env, checks)


def test_mcp_failure_explained(tmp_path):
    env = D.Env(version="0.7.2", key_present=False, mcp_file=True, mcp_started=True,
                mcp=[("browser", False, "npx not found", 0)], node="", folder=tmp_path)
    c = {x.name: x for x in D.run(env)}
    assert c["MCP 'browser'"].status == D.FAIL and "nodejs.org" in c["MCP 'browser'"].fix
    assert c["Node.js"].status == D.WARN


def test_diagnose_phrases():
    for t in ("kya dikkat hai", "Kya dikkat hai?", "diagnose", "Friday, check-up", "dikkat kya hai", "what's wrong"):
        assert D.is_diagnose_ask(t), t
    for t in ("mail check karo", "diagnose why my wifi is slow and fix it", "kya dikkat hai mere code mein"):
        assert not D.is_diagnose_ask(t), t


def test_settings_has_diagnostics(tmp_path):
    from windowsagent.config import Settings
    st = Settings(tmp_path)
    assert ("diagnostics", "Diagnostics") in webui.SECTIONS and "diagnostics" in webui.NO_SAVE
    f = [x for x in webui.schema(st, {}) if x["section"] == "diagnostics"]
    kinds = {x["kind"] for x in f}
    assert {"report", "buttons", "info"} <= kinds
    ids = [b["id"] for x in f if x["kind"] == "buttons" for b in x["buttons"]]
    assert ids == ["diag_run", "diag_copy", "diag_folder"]


def test_page_renders_report_kind():
    js = (Path(__file__).resolve().parents[1] / "windowsagent" / "web" / "rovy.js").read_text("utf-8")
    assert 'f.kind === "report"' in js and '"history", "report"' in js


# ------------------------------------------------------------------ Gmail without MCP

def test_gmail_skill(tmp_path):
    lib = SkillLibrary(tmp_path / "skills")
    names = [s.name for s in lib.match("mail check karo")]
    assert "gmail-check" in names
    body = next(s.body for s in lib.match("inbox dekho") if s.name == "gmail-check")
    assert "mail.google.com" in body and "hand off" in body and "Never type a password" in body


# ------------------------------------------------------------------ wake word: no more YouTube wake-ups

def test_wake_accept():
    from windowsagent.voice import DECOYS, WAKE_MIN_CONF, wake_accept
    w = ["hi rovy", "hey rovy", "ok rovy"]
    assert wake_accept("hi rovy", 0.9, w, media_playing=False)
    assert not wake_accept("hi rovy", 0.6, w, media_playing=False)  # 0.55 used to pass
    assert not wake_accept("hi rovy", 0.95, w, media_playing=True)  # a video is playing
    assert wake_accept("hi rovy stop", 0.9, w, media_playing=True)  # stop works while Friday talks
    assert not wake_accept("rolling", 0.99, w, media_playing=False)  # a decoy never wakes
    assert WAKE_MIN_CONF >= 0.75 and "hi rovy" not in DECOYS and len(DECOYS) > 30


def test_media_playing():
    from windowsagent.audiometer import media_playing
    assert not media_playing([0.0, 0.001, 0.0])
    assert media_playing([0.0, 0.3, 0.0])
    assert not media_playing([])


def test_wake_script_uses_decoys():
    ps = (Path(__file__).resolve().parents[1] / "windowsagent" / "wake.ps1").read_text("utf-8")
    assert "$Decoys" in ps and "$decoy.ContainsKey($res.Text)" in ps


# ------------------------------------------------------------------ black window, size, talking blob

def test_glass_off_on_battery_saver_and_safe_drawing():
    from windowsagent import glass
    assert glass.want_glass("glass", False, transparency=True, battery=False, saver=False)
    assert not glass.want_glass("glass", False, transparency=True, battery=False, saver=True)
    assert not glass.want_glass("glass", False, transparency=True, battery=False, saver=False, safe_drawing=True)
    assert glass.TINT_DARK >> 24 and glass.TINT_DARK != 0  # a see-through grey under the blur, never black


def test_safe_drawing_setting(tmp_path):
    from windowsagent.config import Settings
    st = Settings(tmp_path)
    assert st.safe_drawing is False
    f = [x for x in webui.schema(st, {}) if x["key"] == "safe_drawing"]
    assert f and f[0]["section"] == "look"
    webui.apply(st, {"safe_drawing": True})
    assert st.safe_drawing is True


def test_page_compact_pill_and_ping():
    web = Path(__file__).resolve().parents[1] / "windowsagent" / "web"
    js, css = (web / "rovy.js").read_text("utf-8"), (web / "rovy.css").read_text("utf-8")
    assert 'case "ping": send({ a: "pong" })' in js and 'toggle("compact"' in js
    assert "body.compact .ph { flex-direction: column" in css and "max-height: 170px" in css
    assert 'mood === "talking"' in js and "b.mouth" in js  # the mouth opens and closes while Friday speaks


def test_pill_has_close_button():
    web = Path(__file__).resolve().parents[1] / "windowsagent" / "web"
    html, js, css = ((web / n).read_text("utf-8") for n in ("rovy.html", "rovy.js", "rovy.css"))
    assert 'id="pclose"' in html and 'send({ a: "close" })' in js
    assert "body.waitcard .pclose { display: none; }" in css  # an Allow card must be answered, not hidden


def test_background_messages_do_not_pop_rovy():
    src = (Path(__file__).resolve().parents[1] / "windowsagent" / "gui.py").read_text("utf-8")
    assert "if self.user_turn():" in src  # errors show only while he is using Friday
    assert 'wx.CallAfter(self.note_recent, "system", t)' in src  # the speaker's notes never replace an answer
    assert "and not self.pill.answer:" in src
