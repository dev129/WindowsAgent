"""0.11: several certain actions from one model reply (do_steps)."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_core import FakeDevice, ScriptedLLM, el, screen, settings  # noqa: E402

from windowsagent import VERSION, guide, tools  # noqa: E402
from windowsagent import gate as G  # noqa: E402
from windowsagent.agent import AgentLoop  # noqa: E402


def step(tool, **kw):
    base = {"tool": tool, "element_id": 0, "x": 0, "y": 0, "text": "", "press_enter": False, "keys": "",
            "direction": "down", "amount": 0, "seconds": 0}
    return {**base, **kw}


class StepDevice(FakeDevice):
    """Each click moves to the next screen (ids shift there)."""


def run(tmp_path, screens, calls, answers=(), guide_mode=False):
    gate = G.UserGate()
    answers = list(answers)
    gate.on_wait = lambda kind, msg, soft: threading.Timer(0.01, lambda: gate.press(answers.pop(0) if answers else G.STOP)).start()
    dev = FakeDevice(screens)
    llm = ScriptedLLM(calls)
    recs = []
    loop = AgentLoop(settings(tmp_path), dev, gate, log=lambda k, t: None, status=lambda s: None,
                     clients={"claude": llm, "gemini": llm}, sleep=lambda s: None)
    loop.on_timing = recs.append
    loop.running = True
    loop.guide = guide_mode
    loop.run_task("do it", from_current=False)
    return dev, llm, recs


def last_result(llm):
    msgs = llm.bodies[-1]["messages"]
    return json.dumps([b for m in msgs if m["role"] == "user" for b in m["content"] if b.get("type") == "tool_result"][-1])


def test_tool_is_defined_and_strict():
    d = {t["name"]: t for t in tools.definitions()}["do_steps"]
    item = d["input_schema"]["properties"]["steps"]["items"]
    assert set(item["required"]) == set(item["properties"]) and item["additionalProperties"] is False
    assert "do_steps" not in guide.TOOLS


def test_steps_run_in_order_in_one_model_call(tmp_path):
    a = screen(el(1, "Edit", "Search", editable=True, patterns=frozenset({"value"})), el(2, "Button", "Go"))
    dev, llm, recs = run(tmp_path, [a], [
        ("do_steps", {"steps": [step("type_text", element_id=1, text="gate 2027"), step("click", element_id=2),
                                step("press_keys", keys="ctrl+l")]}),
        ("finish", {"summary": "ok", "success": True})])
    assert dev.actions == [("type", 1, "gate 2027", False), ("click", 2), ("keys", "ctrl+l")]
    assert len(llm.bodies) == 2  # one call planned three actions
    assert recs[-1]["how"].get("batched") == 3


def test_element_is_found_again_after_ids_shift(tmp_path):
    first = screen(el(1, "Button", "Menu"), el(2, "Button", "Save"))
    # after the click a banner appears at the top: "Save" is now id 3
    second = screen(el(1, "Text", "Saved draft"), el(2, "Button", "Menu"), el(3, "Button", "Save"))
    dev, llm, recs = run(tmp_path, [first, second], [
        ("do_steps", {"steps": [step("click", element_id=1), step("click", element_id=2)]}),
        ("finish", {"summary": "ok", "success": True})])
    assert dev.actions == [("click", 1), ("click", 3)]


def test_stops_when_the_element_is_gone(tmp_path):
    first = screen(el(1, "Button", "Next"), el(2, "Button", "Continue"))
    second = screen(el(1, "Text", "Loading"))
    dev, llm, recs = run(tmp_path, [first, second], [
        ("do_steps", {"steps": [step("click", element_id=1), step("click", element_id=2), step("press_keys", keys="enter")]}),
        ("finish", {"summary": "ok", "success": True})])
    assert dev.actions == [("click", 1)]
    r = last_result(llm)
    assert "isn't on the window any more" in r and "Loading" in r


def test_a_denied_send_stops_the_rest(tmp_path):
    box = el(1, "Edit", "Type a message", editable=True, patterns=frozenset({"value"}))
    a = screen(box, el(2, "Button", "Attach"), process="whatsapp.exe", title="WhatsApp")
    dev, llm, recs = run(tmp_path, [a], [
        ("do_steps", {"steps": [step("type_text", element_id=1, text="hi", press_enter=True), step("click", element_id=2)]}),
        ("finish", {"summary": "ok", "success": True})], answers=[G.DENY])
    assert dev.actions == []  # nothing typed or sent, the click after it never ran
    assert "did not approve" in last_result(llm)


def test_only_desktop_actions_and_max_five(tmp_path):
    a = screen(el(1, "Button", "A"))
    dev, llm, recs = run(tmp_path, [a], [
        ("do_steps", {"steps": [step("press_keys", keys="tab")] * 7}),
        ("do_steps", {"steps": [step("press_keys", keys="tab"), {"tool": "open_url"}]}),
        ("finish", {"summary": "ok", "success": True})])
    assert dev.actions.count(("keys", "tab")) == 6  # 5 from the first call, 1 from the second
    body = json.dumps(llm.bodies[-1]["messages"])
    assert "Only the first 5 steps" in body and "can't be used in do_steps" in body


def test_guide_mode_refuses_do_steps(tmp_path):
    a = screen(el(1, "Button", "A"))
    dev, llm, recs = run(tmp_path, [a], [("do_steps", {"steps": [step("click", element_id=1)]}),
                                         ("finish", {"summary": "ok", "success": True})], guide_mode=True)
    assert dev.actions == [] and "Refused: guide mode" in last_result(llm)


def test_version():
    assert VERSION == "0.11.0"
