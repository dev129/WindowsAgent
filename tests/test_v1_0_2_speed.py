"""1.0.2 speed fixes: only the newest window goes to the model in full, the last model left gets 60 s,
and the speed line / Diagnostics show what is really slow."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from windowsagent import agent as A, backup, diagnose as D, timing  # noqa: E402
from windowsagent import gate as G  # noqa: E402
from windowsagent.agent import AgentLoop  # noqa: E402
from windowsagent.config import Settings  # noqa: E402
from test_core import FakeDevice, ScriptedLLM, el, screen, settings  # noqa: E402


def _run(tmp_path, dev, calls, task="kaam karo"):
    llm = ScriptedLLM(calls)
    loop = AgentLoop(settings(tmp_path), dev, G.UserGate(), log=lambda k, t: None, status=lambda s: None,
                     clients={"claude": llm}, sleep=lambda s: None)
    loop.running = True
    loop.run_task(task, from_current=False)
    return llm


def _user_texts(body):
    out = []
    for m in body["messages"]:
        if m["role"] != "user":
            continue
        for b in m["content"]:
            if b["type"] == "text":
                out.append(b["text"])
            elif b["type"] == "tool_result":
                out += [c["text"] for c in b["content"] if c["type"] == "text"]
    return out


def _three_windows():
    return [screen(el(1, "Button", "AlphaButton"), title="Window one"),
            screen(el(1, "Button", "BetaButton"), title="Window two"),
            screen(el(1, "Button", "GammaButton"), title="Window three")]


# ---------------------------------------------------------------- A. only the newest window in full

def test_old_windows_shrink_to_one_line(tmp_path):
    calls = [("click", {"element_id": 1}), ("click", {"element_id": 1}), ("finish", {"summary": "ok", "success": True})]
    llm = _run(tmp_path, FakeDevice(_three_windows()), calls, "teen jagah click karo")
    last = _user_texts(llm.bodies[-1])
    sent = "\n".join(last)
    assert "teen jagah click karo" in last[0]                     # the task is never cut
    assert "GammaButton" in last[-1]                               # newest window in full
    assert "AlphaButton" not in sent and "BetaButton" not in sent  # old element lists are gone
    assert sent.count("Older window, not current") == 2
    assert 'Window: "Window one"' in last[0] and 'Window: "Window two"' in last[1]  # app + title stay
    # the call that first saw window two still got it in full
    assert "BetaButton" in _user_texts(llm.bodies[1])[-1]
    assert "AlphaButton" not in "\n".join(_user_texts(llm.bodies[1]))  # shrinks from step 2 on


def test_unchanged_window_keeps_the_last_full_text(tmp_path):
    same = screen(el(1, "Button", "AlphaButton"), el(2, "Button", "Other"), title="Window one")
    calls = [("scroll", {"direction": "down", "amount": 1}), ("finish", {"summary": "ok", "success": True})]
    llm = _run(tmp_path, FakeDevice([same]), calls)
    last = _user_texts(llm.bodies[-1])
    assert "unchanged since the last screen" in last[-1]
    assert "AlphaButton" in last[0] and "Older window" not in "\n".join(last)  # the model is told to use it


def test_old_screenshots_are_dropped_but_the_newest_stays(tmp_path):
    dev = FakeDevice(_three_windows())
    dev.capture = lambda sc: "SU1BR0U="
    calls = [("look_at_screen", {"question": "a"}), ("click", {"element_id": 1}),
             ("look_at_screen", {"question": "b"}), ("finish", {"summary": "ok", "success": True})]
    llm = _run(tmp_path, dev, calls)
    body = llm.bodies[-1]

    def images(m):
        n = sum(1 for b in m["content"] if b.get("type") == "image")
        return n + sum(1 for b in m["content"] if b.get("type") == "tool_result"
                       for c in b["content"] if c.get("type") == "image")
    users = [m for m in body["messages"] if m["role"] == "user"]
    assert images(users[-1]) == 1 and sum(images(m) for m in users[:-1]) == 0


def test_masked_screen_text_is_still_cut_cleanly():
    h = A.ScreenHistory()
    scr = 'App: chrome (chrome.exe)\nWindow: "Bank"\n[1] Edit "card 4111 1111 1111 1111"'
    blk = A._text("Clicked.\n" + scr)
    msgs = [{"role": "user", "content": [blk]}]
    h.add(blk, scr)
    h.compact(msgs)
    blk["text"] = blk["text"].replace("4111 1111 1111 1111", "[hidden]")  # masking changes the length
    newer = A._text("Typed.\nApp: chrome (chrome.exe)\nWindow: \"Bank 2\"")
    msgs.append({"role": "user", "content": [newer]})
    h.add(newer, 'App: chrome (chrome.exe)\nWindow: "Bank 2"')
    h.compact(msgs)
    assert blk["text"].startswith("Clicked.\n(Older window, not current: App: chrome (chrome.exe)")
    assert "4111" not in blk["text"] and "[hidden]" not in blk["text"]


# ---------------------------------------------------------------- B. the last model left gets 60 s

def _gemini_loop(tmp_path, chain_on=True, clients=None):
    s = Settings(tmp_path)
    s.set_api_key("gemini", "g-test")
    s.provider = "gemini"
    s.backup_chain = chain_on
    return AgentLoop(s, FakeDevice([screen(el(1, "Button", "Save"))]), G.UserGate(), log=lambda k, t: None,
                     status=lambda s: None, clients=clients, sleep=lambda s: None)


def test_last_backup_gets_sixty_seconds(tmp_path):
    loop = _gemini_loop(tmp_path)
    loop._chain = ["gemini-backup"]
    name, client = loop._next_backup()
    assert name == "Gemini (gemini-3.8-flash)" and client._deadline() == 60.0
    loop2 = _gemini_loop(tmp_path, clients={"ollama": object()})
    loop2._chain = ["gemini-backup", "ollama"]
    _, c2 = loop2._next_backup()
    assert c2._deadline() == 25.0  # something is still left after it: normal limit


def test_main_model_gets_sixty_seconds_only_with_no_backup(tmp_path):
    assert _gemini_loop(tmp_path).clients["gemini"]._deadline() == 25.0
    assert _gemini_loop(tmp_path, chain_on=False).clients["gemini"]._deadline() == 60.0
    assert backup.last_try_limit(90) == 90.0 and backup.last_try_limit(0) == 0.0


# ---------------------------------------------------------------- C. honest speed numbers

def _rec(ok, steps, total, model, wait, calls=None):
    r = {"ok": ok, "steps": steps, "total_ms": total, "model_ms": model, "observe_ms": 0, "act_ms": 0,
         "wait_ms": wait, "how": {}, "first_action_ms": None}
    if calls is not None:
        r["calls"] = calls
    return r


def test_speed_line_skips_old_tasks_and_names_waiting_time():
    old = [_rec(True, 2, 32890, 31574, 0), _rec(False, 1, 728276, 627018, 101205), _rec(False, 1, 37980, 0, 0)]
    new = _rec(False, 4, 134703, 95595, 27245, [{"m": "gemini-helium", "ms": 25040, "st": "timeout"}])
    s = timing.summary(old + [new])
    text = timing.summary_text(s)
    assert s["n"] == 1 and round(s["model_s"], 1) == 23.9
    assert "of which 27 s waiting for you" in text and "1 of 1 didn't finish" in text
    only_old = timing.summary(old)  # before any 1.0.1 task, the old ones still show
    assert only_old["n"] == 3


def test_diagnostics_times_a_one_word_gemini_reply():
    t = iter([0.0, 12.5])
    slow = D.gemini_check(True, "gemini-helium", lambda: (200, "{}"), clock=lambda: next(t))
    assert slow[1].name == "Gemini speed" and slow[1].status == D.WARN and "12.5 s" in slow[1].detail
    t2 = iter([0.0, 1.2])
    fast = D.gemini_check(True, "gemini-helium", lambda: (200, "{}"), clock=lambda: next(t2))
    assert fast[1].status == D.OK and "answers in 1.2 s" in fast[1].detail


def test_probe_asks_for_minimal_thinking_and_retries_without_it():
    sent = []

    def get(url, headers, data):
        body = json.loads(data)
        sent.append(body["generationConfig"].get("thinkingConfig"))
        return (400, '{"error":{"message":"thinking is not supported"}}') if len(sent) == 1 else (200, "{}")
    assert D.gemini_probe("k", "old-model", get=get)[0] == 200
    assert sent == [{"thinkingLevel": "minimal"}, None]


# ---------------------------------------------------------------- review fixes

def test_unchanged_is_never_said_about_a_window_that_was_cut(tmp_path):
    w1 = screen(el(1, "Button", "AlphaButton"), title="Window one")
    w2 = screen(el(1, "Button", "BetaButton"), title="Window two")
    dev = FakeDevice([w1])
    seen = []

    def snapshot():  # start on window one, look_at_screen sees window two, then back to window one
        seen.append(1)
        return (w2 if len(seen) == 2 else w1).finalize()
    dev.snapshot = snapshot
    dev.capture = lambda sc: "SU1BR0U="
    calls = [("look_at_screen", {"question": "a"}), ("click", {"element_id": 1}),
             ("finish", {"summary": "ok", "success": True})]
    llm = _run(tmp_path, dev, calls)
    assert "BetaButton" in _user_texts(llm.bodies[1])[-1]  # look_at_screen really saw window two
    last = _user_texts(llm.bodies[-1])
    assert "unchanged since the last screen" not in last[-1] and "AlphaButton" in last[-1]


def test_bad_id_window_is_cut_later_too(tmp_path):
    calls = [("click", {"element_id": 99}), ("click", {"element_id": 1}), ("click", {"element_id": 1}),
             ("finish", {"summary": "ok", "success": True})]
    llm = _run(tmp_path, FakeDevice(_three_windows()), calls)
    last = _user_texts(llm.bodies[-1])
    assert "Unknown element_id 99" in last[1] and "AlphaButton" not in "\n".join(last[:-1])


def test_probe_time_counts_only_the_call_that_answered(monkeypatch):
    def get(url, headers, data):
        return (400, '{"error":{"message":"thinking not supported"}}') if "thinkingConfig" in json.loads(data)["generationConfig"] else (200, "{}")
    t = iter([0.0, 30.0])
    res = D.gemini_check(True, "m", lambda: D.gemini_probe("k", "m", get=get), clock=lambda: next(t))
    assert res[1].status == D.OK  # 30 s on the outer clock, but the answering call itself was instant
