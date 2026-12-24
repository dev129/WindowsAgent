"""1.0.1 speed fixes: time limit + instant backup + real Stop, small talk without AI, minimal thinking,
replay of finished tasks ("yaad se"), sentence-by-sentence speech, per-call timing log."""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from windowsagent import agent as A, backup, instant as I, replay as RP, timing, voice as V  # noqa: E402
from windowsagent import gate as G  # noqa: E402
from windowsagent.agent import AgentLoop  # noqa: E402
from windowsagent.config import Settings  # noqa: E402
from windowsagent.llm import ApiError, Cancelled, GeminiClient  # noqa: E402
from test_core import FakeDevice, ScriptedLLM, el, screen, settings  # noqa: E402

OK_BODY = json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}]})
BODY = {"messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}], "max_tokens": 10}


# ---------------------------------------------------------------- 1. time limit, fail fast, Stop

def test_hung_call_is_cut_at_the_time_limit():
    def post(model, key, req):
        time.sleep(5)  # a busy Gemini that never answers in time
        return 200, OK_BODY, None
    c = GeminiClient(lambda: "k", lambda: "gemini-helium", lambda: "minimal", post=post, deadline=lambda: 0.5)
    t0 = time.monotonic()
    with pytest.raises(ApiError) as e:
        c.create_message(BODY)
    took = time.monotonic() - t0
    assert e.value.type == "timeout" and e.value.status == 0 and took < 1.5
    assert backup.should_fall_back(e.value)


def test_stop_cuts_a_call_that_is_still_waiting():
    def post(model, key, req):
        time.sleep(5)
        return 200, OK_BODY, None
    c = GeminiClient(lambda: "k", lambda: "gemini-helium", lambda: "minimal", post=post, deadline=lambda: 30)
    threading.Timer(0.2, c.cancel).start()
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        c.create_message(BODY)
    assert time.monotonic() - t0 < 1.0


def test_busy_model_fails_fast_when_a_backup_waits(monkeypatch):
    calls, slept = [], []
    monkeypatch.setattr("windowsagent.llm.time.sleep", lambda s: slept.append(s))
    busy = json.dumps({"error": {"status": "UNAVAILABLE", "message": "This model is currently experiencing high demand."}})

    def post(model, key, req):
        calls.append(model)
        return 503, busy, None
    fast = GeminiClient(lambda: "k", lambda: "gemini-helium", lambda: "minimal", post=post, fail_fast=lambda: True)
    with pytest.raises(ApiError) as e:
        fast.create_message(BODY)
    assert e.value.status == 503 and calls == ["gemini-helium"] and slept == []  # no waiting on a busy model
    calls.clear()
    slow = GeminiClient(lambda: "k", lambda: "gemini-helium", lambda: "minimal", post=post)
    with pytest.raises(ApiError):
        slow.create_message(BODY)
    assert len(calls) == 3  # with no backup, it still tries the same model a few times (old behaviour)


def test_limit_wait_never_goes_past_the_time_limit(monkeypatch):
    monkeypatch.setattr("windowsagent.llm.time.sleep", lambda s: None)
    err = json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota",
                                "details": [{"retryDelay": "39s"}]}})
    n = []

    def post(model, key, req):
        n.append(1)
        return 429, err, None
    c = GeminiClient(lambda: "k", lambda: "gemini-helium", lambda: "minimal", post=post, deadline=lambda: 25)
    with pytest.raises(ApiError) as e:
        c.create_message(BODY)
    assert e.value.status == 429 and len(n) == 1  # a 39 s wait can't fit in 25 s: give up at once


class FailingGemini:
    name = "Gemini"

    def __init__(self, status=503):
        self.status, self.n = status, 0
        self._model = lambda: "gemini-helium"

    def create_message(self, body):
        self.n += 1
        raise ApiError(self.status, "UNAVAILABLE", "high demand")

    def cancel(self):
        pass


def _gemini_settings(tmp_path):
    s = Settings(tmp_path)
    s.set_api_key("gemini", "g-test")
    s.provider = "gemini"
    return s


def test_agent_moves_to_backup_and_skips_the_busy_model_next_time(tmp_path, monkeypatch):
    backup.clear_busy()
    made = []

    def fake_gemini(key, model, effort, **kw):
        llm = ScriptedLLM([("finish", {"summary": "Ho gaya", "success": True})])
        llm.name, llm._model = "Gemini", model
        made.append(model())
        return llm
    monkeypatch.setattr(A, "GeminiClient", fake_gemini)
    st = _gemini_settings(tmp_path)
    bad = FailingGemini()
    logs, recs = [], []
    loop = AgentLoop(st, FakeDevice([screen(el(1, "Button", "Save"))]), G.UserGate(),
                     log=lambda k, t: logs.append((k, t)), status=lambda s: None,
                     clients={"gemini": bad}, sleep=lambda s: None)
    loop.on_timing = recs.append
    loop.running = True
    loop.run_task("do it", from_current=False)
    assert bad.n == 1 and made == ["gemini-3.8-flash"] and loop.backup_used.startswith("Gemini (")
    assert any("server busy hai" in t for _, t in logs)
    calls = recs[-1]["calls"]
    assert calls[0]["m"] == "gemini-helium" and calls[0]["st"] == "503" and calls[1]["st"] == "ok"
    # second task within 10 minutes: starts on the backup, the busy model isn't asked again
    loop.running = True
    loop.run_task("do it again", from_current=False)
    assert bad.n == 1 and len(made) == 2 and any("abhi busy tha" in t for _, t in logs)
    backup.clear_busy()


def test_stopped_call_time_is_counted_and_summary_names_the_slow_call():
    t = timing.TaskTimer()
    t.steps = 1
    t.call("gemini-helium", 627018, "timeout")
    t.call("gemini-3.8-flash", 2100, "ok")
    rec = t.record("task", False, "gemini", "gemini-helium")
    s = timing.summary([rec])
    text = timing.summary_text(s)
    assert "slowest call 627.0 s (gemini-helium, timeout)" in text and "problems: timeout x1" in text


def test_busy_marks_expire():
    backup.clear_busy()
    backup.mark_busy("gemini-helium", 100.0, for_s=600)
    assert backup.is_busy("gemini-helium", 699.0) and not backup.is_busy("gemini-helium", 700.0)
    assert backup.reason(ApiError(0, "timeout", "x")) == "jawab time pe nahi aaya"


# ---------------------------------------------------------------- 2. small talk

def test_small_talk_needs_no_ai():
    for text, kind in (("hi", "greet"), ("Hi Friday!", "greet"), ("hello yaar", "greet"), ("thank you", "thanks"),
                       ("kaise ho bhai", "how"), ("ok", "ack"), ("bye", "bye")):
        a = I.parse(text)
        assert a is not None and a.kind == "smalltalk" and a.args["kind"] == kind, text
    for text in ("hi, open chrome", "loohe wala", "thanks, ab notepad kholo", "check my calendar for today"):
        a = I.parse(text)
        assert a is None or a.kind != "smalltalk", text
    assert I.parse("good morning friday").kind == "brief"  # the brief command still wins
    assert "Bolo" in I.smalltalk_reply("greet") and I.smalltalk_reply("thanks").startswith("Koi baat nahi")


# ---------------------------------------------------------------- 3. minimal thinking

def test_minimal_thinking_default_and_fallback(tmp_path):
    st = Settings(tmp_path)
    assert st.effort == "minimal" and st.call_limit_s == 25
    st.speed = "fast"
    assert st.effective_effort == "minimal"
    seen = []

    def post(model, key, req):
        seen.append(req["generationConfig"].get("thinkingConfig"))
        if len(seen) == 1:
            return 400, json.dumps({"error": {"message": "thinking level minimal is not supported"}}), None
        return 200, OK_BODY, None
    c = GeminiClient(lambda: "k", lambda: "gemini-helium", lambda: "minimal", post=post)
    c.create_message(BODY)
    assert seen == [{"thinkingLevel": "minimal"}, {"thinkingLevel": "low"}] and c.minimal_rejected
    assert A._api_effort("claude", "minimal") == "low" and A._api_effort("gemini", "minimal") == "minimal"


def test_old_low_effort_moves_to_minimal_once(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"schema": 8, "effort": "low"}))
    st = Settings(tmp_path)
    assert st.effort == "minimal"
    st.effort = "low"  # his own later choice stays
    assert Settings(tmp_path).effort == "low"
    (tmp_path / "settings.json").write_text(json.dumps({"schema": 8, "effort": "high"}))
    assert Settings(tmp_path).effort == "high"


def test_voice_transcribe_uses_minimal():
    gv = V.GeminiVoice(lambda: "k", lambda: "gemini-helium", lambda: "tts", lambda: "Kore", post=lambda *a: (200, "{}"))
    assert gv.stt_body(b"RIFF")["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}


# ---------------------------------------------------------------- 4. replay ("yaad se")

def _run(tmp_path, dev, calls, task, store, gate=None):
    llm = ScriptedLLM(calls)
    logs, recs = [], []
    loop = AgentLoop(settings(tmp_path), dev, gate or G.UserGate(), log=lambda k, t: logs.append((k, t)),
                     status=lambda s: None, clients={"claude": llm}, sleep=lambda s: None)
    loop.replays = store
    loop.on_timing = recs.append
    loop.running = True
    loop.run_task(task, from_current=False)
    return llm, logs, dev


def _notepad():
    return [screen(el(1, "Edit", "Text editor", editable=True, patterns=frozenset({"value"})),
                   el(2, "Button", "Save")), screen(el(1, "Edit", "Text editor"), el(2, "Button", "Save"))]


def test_finished_task_is_replayed_without_ai(tmp_path):
    store = RP.ReplayStore(tmp_path)
    calls = [("type_text", {"element_id": 1, "text": "hello", "press_enter": False}), ("click", {"element_id": 2}),
             ("finish", {"summary": "Likh ke save kar diya", "success": True})]
    llm, logs, dev = _run(tmp_path, FakeDevice(_notepad()), calls, "notepad mein hello likh ke save karo", store)
    assert len(llm.bodies) == 3 and store.count() == 1
    assert any("yaad kar liya" in t for _, t in logs)
    saved = json.loads((tmp_path / "replays.json").read_text("utf-8"))
    entry = next(iter(saved.values()))
    assert [s["tool"] for s in entry["steps"]] == ["type_text", "click"]
    assert entry["steps"][1]["el"] == {"ctype": "Button", "name": "Save", "aid": ""}
    # same request again: no model call at all, same actions on the new screen
    llm2, logs2, dev2 = _run(tmp_path, FakeDevice(_notepad()), [], "Notepad mein hello likh ke save karo", store)
    assert llm2.bodies == []
    assert ("type", 1, "hello", False) in dev2.actions and ("click", 2) in dev2.actions
    assert any("yaad se, bina AI ke" in t for k, t in logs2 if k == "agent")


def test_replay_miss_hands_over_to_ai_with_a_note(tmp_path):
    store = RP.ReplayStore(tmp_path)
    calls = [("click", {"element_id": 2}), ("finish", {"summary": "Save kar diya", "success": True})]
    _run(tmp_path, FakeDevice(_notepad()), calls, "notepad save karo", store)
    assert store.count() == 1
    other = [screen(el(1, "Edit", "Text editor"), el(3, "Button", "Cancel"))]
    llm, logs, _ = _run(tmp_path, FakeDevice(other), [("finish", {"summary": "Nahi mila", "success": False})],
                        "notepad save karo", store)
    assert len(llm.bodies) == 1 and "saved recipe" in json.dumps(llm.bodies[0])
    assert any("yahan nahi chala" in t for _, t in logs)


def test_fresh_skips_replay_once(tmp_path):
    store = RP.ReplayStore(tmp_path)
    calls = [("click", {"element_id": 2}), ("finish", {"summary": "Save kar diya", "success": True})]
    _run(tmp_path, FakeDevice(_notepad()), calls, "notepad save karo", store)
    llm, _, _ = _run(tmp_path, FakeDevice(_notepad()), list(calls), "fresh: notepad save karo", store)
    assert len(llm.bodies) == 2 and "fresh" not in json.dumps(llm.bodies[0]["messages"][0]).lower()[:80]


def test_what_is_never_kept(tmp_path):
    assert not RP.task_cacheable("aaj ka weather kya hai")
    assert not RP.task_cacheable("is window ko band karo")
    assert not RP.task_cacheable("check my calendar for today")
    assert RP.task_cacheable("youtube pe lofi chalao")
    assert not RP.summary_reusable("Jaipur mein 18 degree hai")
    rec = RP.Recorder()
    rec.add("delete_files", {"paths": ["x"]}, None, True)
    assert rec.poisoned == "tool delete_files"
    rec = RP.Recorder()
    s = screen(el(1, "Edit", "Password", is_password=True)).finalize()
    rec.add("type_text", {"element_id": 1, "text": "x"}, s, True)
    assert rec.poisoned
    # a task that needed his Allow is not kept
    store = RP.ReplayStore(tmp_path)
    assert not store.keep("notepad save karo", RP.Recorder(poisoned="needed you", steps=[{"tool": "wait", "inp": {}}]), "ok")


# ---------------------------------------------------------------- 5. speak sooner

def test_sentences_split_and_play_in_order():
    assert V.split_sentences("Ho gaya. Chrome khol diya! Aur kuch?") == ["Ho gaya. Chrome khol diya!", "Aur kuch?"]
    assert V.split_sentences("Ek. Do. Teen. Char. Paanch. Chhe.", first_min=1) == ["Ek.", "Do.", "Teen.", "Char. Paanch. Chhe."]
    made, played = [], []

    class G2:
        def tts(self, t):
            made.append(t)
            time.sleep(0.05 if t.startswith("Pehli") else 0.2)
            return t.encode()
    sp = V.Speaker(G2(), lambda: True, play_wav=lambda w: played.append(w.decode()), sapi_say=lambda t: None)
    t0 = time.monotonic()
    first_at = []
    sp.play_wav = lambda w: (first_at.append(time.monotonic() - t0) if not first_at else None, played.append(w.decode()))
    who = sp.speak_now("Pehli line yeh hai. Doosri line thodi lambi hai. Teesri line bhi hai.")
    assert who == "gemini" and played == ["Pehli line yeh hai.", "Doosri line thodi lambi hai.", "Teesri line bhi hai."]
    assert first_at[0] < 0.15  # started after the first sentence, not after the whole reply


def test_failed_sentence_falls_back_to_windows_voice():
    said = []

    class G3:
        def tts(self, t):
            if "Doosri" in t:
                raise RuntimeError("quota")
            return b"x"
    sp = V.Speaker(G3(), lambda: True, play_wav=lambda w: None, sapi_say=said.append)
    assert sp.speak_now("Pehli line yeh hai. Doosri line yeh hai. Teesri line.") == "windows"
    assert said == ["Doosri line yeh hai. Teesri line."]


# ---------------------------------------------------------------- fresh-review fixes

def test_stop_pressed_before_a_new_call_still_stops_it():
    stop = {"on": True}  # Stop already pressed: the client's own flag was reset, the loop's is not

    def post(model, key, req):
        time.sleep(5)
        return 200, OK_BODY, None
    c = GeminiClient(lambda: "k", lambda: "gemini-3.8-flash", lambda: "minimal", post=post, deadline=lambda: 30,
                     stopped=lambda: stop["on"])
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        c.create_message(BODY)
    assert time.monotonic() - t0 < 0.5


def test_half_replayed_task_does_not_overwrite_the_recipe(tmp_path):
    store = RP.ReplayStore(tmp_path)
    calls = [("type_text", {"element_id": 1, "text": "hello", "press_enter": False}), ("click", {"element_id": 2}),
             ("finish", {"summary": "Save kar diya", "success": True})]
    _run(tmp_path, FakeDevice(_notepad()), calls, "notepad mein hello likh ke save karo", store)
    no_save = [screen(el(1, "Edit", "Text editor"), el(3, "Button", "Cancel")), screen(el(1, "Edit", "Text editor"))]
    _run(tmp_path, FakeDevice(no_save), [("finish", {"summary": "Ho gaya", "success": True})],
         "notepad mein hello likh ke save karo", store)
    entry = store.get("notepad mein hello likh ke save karo")
    assert entry and [s["tool"] for s in entry["steps"]] == ["type_text", "click"]  # the full recipe stays


def test_replay_stops_when_another_app_is_in_front(tmp_path):
    store = RP.ReplayStore(tmp_path)
    calls = [("press_keys", {"keys": "ctrl+s"}), ("finish", {"summary": "Save kar diya", "success": True})]
    _run(tmp_path, FakeDevice(_notepad()), calls, "save karo", store)
    assert store.count() == 1
    chrome = [screen(el(1, "Button", "Save"), process="chrome.exe", title="Chrome")]
    llm, logs, dev = _run(tmp_path, FakeDevice(chrome), [("finish", {"summary": "ok", "success": True})], "save karo", store)
    assert ("keys", "ctrl+s") not in dev.actions and len(llm.bodies) == 1  # no key press into the wrong app


def test_several_matching_elements_are_not_guessed():
    s = screen(el(1, "Button", "Delete"), el(2, "Button", "Delete")).finalize()
    assert RP.find(s, {"ctype": "Button", "name": "Delete", "aid": ""}) is None
    one = screen(el(1, "Button", "Delete")).finalize()
    assert RP.find(one, {"ctype": "Button", "name": "Delete", "aid": ""}).id == 1


def test_personal_details_are_never_kept():
    assert not RP.task_cacheable("ravi@example.com ko mail kholo")
    assert not RP.task_cacheable("9876543210 pe call lagao")
    rec = RP.Recorder()
    rec.add("open_url", {"url": "https://example.com/?phone=9876543210"}, None, True)
    assert rec.poisoned == "private text"


def test_stop_drops_unspoken_sentences():
    played = []

    class Slow:
        def tts(self, t):
            time.sleep(0.3)
            return t.encode()
    sp = V.Speaker(Slow(), lambda: True, play_wav=lambda w: played.append(w), sapi_say=lambda t: played.append(t))
    threading.Timer(0.1, sp.stop).start()
    t0 = time.monotonic()
    sp.speak_now("Pehli line yeh hai. Doosri line yeh hai.")
    assert played == [] and time.monotonic() - t0 < 0.5
