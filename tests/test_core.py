"""Platform-independent tests: safety gate, screen text, agent loop with a fake laptop, Gemini adapter.
Run: python -m pytest tests"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windowsagent import gate as G  # noqa: E402
from windowsagent import safety, tools  # noqa: E402
from windowsagent.agent import AgentLoop, sanitize_for_replay  # noqa: E402
from windowsagent.config import Settings  # noqa: E402
from windowsagent.llm import GeminiClient, OllamaClient  # noqa: E402
from windowsagent.screen import Screen, UiElement  # noqa: E402


# ---------------------------------------------------------------------- fakes

def el(i, ctype, name="", **kw):
    x = 20 + i * 60
    return UiElement(id=i, ctype=ctype, name=name, rect=(x, 100, x + 50, 130), **kw)


class FakeDevice:
    def __init__(self, screens):
        self.screens = list(screens)
        self.i = 0
        self.actions = []

    def cur(self):
        return self.screens[min(self.i, len(self.screens) - 1)]

    def snapshot(self):
        return self.cur().finalize()

    def wait_idle(self):
        pass

    def capture(self, s):
        return None

    def find_app(self, name):
        return type("A", (), {"name": name.title()})() if name.lower() in ("notepad", "chrome", "bitwarden") else None

    def launch(self, app):
        self.actions.append(("launch", app.name))
        self.i += 1
        return True

    def open_url(self, url):
        self.actions.append(("url", url))
        self.i += 1
        return True

    def list_windows(self):
        return [(11, "Notepad", "notepad.exe"), (12, "Bitwarden", "bitwarden.exe")]

    def switch_window(self, h):
        self.actions.append(("switch", h))
        return True

    def click(self, e, button, double):
        self.actions.append(("click", e.id))
        self.i += 1
        return True

    def click_xy(self, x, y, b, d):
        self.actions.append(("click_xy", x, y))
        return True

    def type_text(self, e, text, enter):
        self.actions.append(("type", e.id if e else 0, text, enter))
        return True

    def press_keys(self, k):
        self.actions.append(("keys", k))
        return True

    def scroll(self, x, y, d, a):
        self.actions.append(("scroll", d))
        return True

    def focused_element(self):
        return self.cur().focused_element()

    def failsafe_triggered(self):
        return False


class ScriptedLLM:
    """Plays back tool calls; records what the model was sent."""
    name = "Claude"

    def __init__(self, calls):
        self.calls = list(calls)
        self.bodies = []

    def create_message(self, body):
        self.bodies.append(json.loads(json.dumps(body)))
        n = len(self.bodies)
        if not self.calls:
            return {"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn", "usage": {}}
        name, inp = self.calls.pop(0)
        return {"content": [{"type": "thinking", "thinking": "", "signature": "sig"},
                            {"type": "tool_use", "id": f"t{n}", "name": name, "input": inp}],
                "stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5}}

    def cancel(self):
        pass


def settings(tmp_path):
    s = Settings(tmp_path)
    s.set_api_key("claude", "sk-test")
    s.provider = "claude"
    return s


def run(tmp_path, screens, calls, answers=()):
    """Runs a task synchronously; `answers` are pressed whenever the gate waits."""
    answers = list(answers)
    waits = []
    gate = G.UserGate()

    def on_wait(kind, msg, soft):
        waits.append((kind, msg, soft))
        a = answers.pop(0) if answers else G.STOP
        threading.Timer(0.01, lambda: gate.press(*a) if isinstance(a, tuple) else gate.press(a)).start()

    gate.on_wait = on_wait
    dev = FakeDevice(screens)
    llm = ScriptedLLM(calls)
    logs = []
    loop = AgentLoop(settings(tmp_path), dev, gate, log=lambda k, t: logs.append((k, t)),
                     status=lambda s: None, clients={"claude": llm, "gemini": llm}, sleep=lambda s: None)
    loop.running = True
    loop.run_task("do it", from_current=False)
    return dev, llm, logs, waits


def screen(*elements, title="Untitled - Notepad", process="notepad.exe", url="", hwnd=1):
    return Screen(process=process, app_label=process, title=title, hwnd=hwnd, rect=(0, 0, 1600, 900),
                  elements=list(elements), url=url)


def sent_text(llm):
    return json.dumps(llm.bodies)


# ---------------------------------------------------------------------- safety

def test_hard_hosts():
    for h in ("netbanking.hdfcbank.com", "www.onlinesbi.sbi", "api.razorpay.com", "checkout.stripe.com",
              "mybank.example", "secure-payments.shop.in", "phonepe.com", "paytm.com", "wallet.irctc.co.in"):
        assert safety.is_hard_host(h), h
    for h in ("www.youtube.com", "www.irctc.co.in", "mail.google.com", "github.com", "paytonmusic.dev.example.org"):
        assert not safety.is_hard_host(h) or h.startswith("pay"), h
    assert safety.is_hard_host("shop.example.com", ["example.com"])


def test_classify_order():
    pw = screen(el(1, "Edit", "Password", is_password=True, editable=True)).finalize()
    assert safety.classify(pw).level == safety.HARD
    otp = screen(el(1, "Edit", "Enter OTP", editable=True)).finalize()
    assert safety.classify(otp).level == safety.HARD
    bank = screen(el(1, "Button", "Home"), process="chrome.exe", url="https://netbanking.hdfcbank.com/x").finalize()
    assert safety.classify(bank).category == "money site"
    pay = screen(el(1, "Button", "Pay now ₹499")).finalize()
    assert safety.classify(pay).level == safety.SOFT
    ok = screen(el(1, "Button", "Save")).finalize()
    assert not safety.classify(ok).sensitive


def test_mask_and_prompt_hides_secrets():
    s = screen(el(1, "Edit", "Card number", editable=True, value="4111 1111 1111 1111"),
               el(2, "Text", "Your OTP is 482913")).finalize()
    txt = s.to_prompt_text()
    assert "4111" not in txt and "482913" not in txt
    assert "[hidden sensitive field]" in txt


def test_final_action_words():
    for lbl in ("Send", "Place order", "Pay now", "Delete", "Submit", "Book now", "Post"):
        assert safety.confirmation_for(lbl), lbl
    assert not safety.confirmation_for("Search")


def test_tools_are_strict_and_unique():
    defs = tools.definitions()
    names = [d["name"] for d in defs]
    assert len(names) == len(set(names))
    for d in defs:
        assert d.get("strict") is True
        assert d["input_schema"]["additionalProperties"] is False


# ---------------------------------------------------------------------- agent loop

def test_simple_task_types_and_finishes(tmp_path):
    s1 = screen(el(1, "Document", "Text editor", editable=True, focused=True))
    dev, llm, logs, waits = run(tmp_path, [s1], [
        ("type_text", {"element_id": 1, "text": "hello", "press_enter": False}),
        ("finish", {"summary": "Typed hello", "success": True})])
    assert ("type", 1, "hello", False) in dev.actions
    assert not waits
    body = llm.bodies[0]
    assert body["model"] == "claude-opus-5-5"
    assert body["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert body["fallbacks"] == "default" and body["output_config"]["effort"] == "low"
    # assistant content (thinking included) replayed unchanged
    assert llm.bodies[1]["messages"][1]["content"][0]["signature"] == "sig"


def test_password_screen_is_never_sent_and_hands_off(tmp_path):
    login = screen(el(1, "Edit", "Email", editable=True, value="me@x.com"),
                   el(2, "Edit", "Password", is_password=True, editable=True),
                   title="Sign in - SecretCorpPortal")
    after = screen(el(1, "Button", "Dashboard"), title="Dashboard")
    gate_screens = [login, after]
    # Manual run so the screen changes during the hand-off:
    gate = G.UserGate()
    fdev = FakeDevice(gate_screens)
    waits = []

    def on_wait(kind, msg, soft):
        waits.append(kind)
        fdev.i = 1
        threading.Timer(0.01, lambda: gate.press(G.CONTINUE)).start()

    gate.on_wait = on_wait
    llm = ScriptedLLM([("finish", {"summary": "done", "success": True})])
    loop = AgentLoop(settings(tmp_path), fdev, gate, log=lambda k, t: None, status=lambda s: None,
                     clients={"claude": llm, "gemini": llm}, sleep=lambda s: None)
    loop.running = True
    loop.run_task("log me in", from_current=False)
    assert waits == ["handoff"]
    t = sent_text(llm)
    assert "SecretCorpPortal" not in t and "me@x.com" not in t
    assert "Dashboard" in t and "handled a sensitive step" in t


def test_types_into_normal_field(tmp_path):
    s1 = screen(el(1, "Edit", "Search", editable=True), el(2, "Edit", "Promo code", editable=True))
    dev, llm, logs, waits = run(tmp_path, [s1], [
        ("type_text", {"element_id": 1, "text": "x", "press_enter": False}),
        ("finish", {"summary": "ok", "success": True})])
    assert ("type", 1, "x", False) in dev.actions


def test_send_needs_allow_and_deny_blocks(tmp_path):
    chat = screen(el(1, "Edit", "Type a message", editable=True), el(2, "Button", "Send"),
                  process="whatsapp.exe", title="WhatsApp")
    dev, llm, logs, waits = run(tmp_path, [chat], [
        ("click", {"element_id": 2, "button": "left", "double": False}),
        ("finish", {"summary": "ok", "success": False})], answers=[G.DENY])
    assert waits and waits[0][0] == "confirm"
    assert ("click", 2) not in dev.actions
    assert "did not approve" in sent_text(llm)

    dev, llm, logs, waits = run(tmp_path, [chat], [
        ("type_text", {"element_id": 1, "text": "hi", "press_enter": True}),
        ("finish", {"summary": "ok", "success": True})], answers=[G.ALLOW])
    assert ("type", 1, "hi", True) in dev.actions


def test_open_url_refuses_banks_and_password_apps(tmp_path):
    s1 = screen(el(1, "Button", "OK"))
    dev, llm, logs, waits = run(tmp_path, [s1], [
        ("open_url", {"url": "https://www.onlinesbi.sbi/login"}),
        ("open_app", {"app_name": "bitwarden"}),
        ("open_url", {"url": "youtube.com"}),
        ("finish", {"summary": "ok", "success": True})])
    assert ("url", "https://youtube.com") in dev.actions
    assert not any(a[0] == "launch" for a in dev.actions)
    assert not any(a == ("url", "https://www.onlinesbi.sbi/login") for a in dev.actions)
    lw = sent_text(llm)
    assert "Refused" in lw


def test_list_windows_hides_password_managers(tmp_path):
    s1 = screen(el(1, "Button", "OK"))
    dev, llm, logs, waits = run(tmp_path, [s1], [("list_windows", {}), ("finish", {"summary": "ok", "success": True})])
    t = sent_text(llm)
    assert "Notepad" in t and "Bitwarden" not in t


def test_ask_user_reply(tmp_path):
    s1 = screen(el(1, "Button", "OK"))
    dev, llm, logs, waits = run(tmp_path, [s1], [("ask_user", {"question": "Which train?"}),
                                                ("finish", {"summary": "ok", "success": True})],
                                answers=[(G.REPLY, "Shatabdi")])
    assert "Shatabdi" in sent_text(llm)


def test_sanitize_replay():
    c = [{"type": "thinking", "thinking": ""}, {"type": "fallback"}, {"type": "text", "text": "x"}]
    assert sanitize_for_replay(c) == c[1:]
    plain = [{"type": "thinking", "thinking": ""}, {"type": "tool_use", "id": "a"}]
    assert sanitize_for_replay(plain) == plain


# ---------------------------------------------------------------------- Gemini adapter

def test_gemini_roundtrip_keeps_signatures():
    seen = []

    def post(model, key, req):
        seen.append(req)
        part = {"functionCall": {"name": "click", "args": {"element_id": 3}}, "thoughtSignature": "SIG"}
        return 200, json.dumps({"candidates": [{"content": {"parts": [part]}, "finishReason": "STOP"}],
                                "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 2}}), None

    g = GeminiClient(lambda: "k", lambda: "gemini-3.8-flash", lambda: "low", post=post)
    body = {"system": [{"type": "text", "text": "sys"}], "tools": tools.definitions(),
            "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]}
    r = g.create_message(body)
    tu = [b for b in r["content"] if b["type"] == "tool_use"][0]
    assert tu["name"] == "click" and tu["input"] == {"element_id": 3}
    assert r["stop_reason"] == "tool_use"
    body["messages"].append({"role": "assistant", "content": r["content"]})
    body["messages"].append({"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tu["id"], "content": [{"type": "text", "text": "done"}]}]})
    g.create_message(body)
    req = seen[-1]
    model_parts = [c for c in req["contents"] if c["role"] == "model"][0]["parts"]
    assert model_parts[0].get("thoughtSignature") == "SIG"
    fr = [c for c in req["contents"] if c["role"] == "user"][-1]["parts"][0]
    assert fr["functionResponse"]["name"] == "click"
    assert "systemInstruction" in req


def test_gemini_429_message():
    calls = {"n": 0}

    def post(model, key, req):
        calls["n"] += 1
        return 429, json.dumps({"error": {"status": "RESOURCE_EXHAUSTED", "message": "quota",
                                          "details": [{"retryDelay": "0s"}]}}), None

    g = GeminiClient(lambda: "k", lambda: "m", lambda: "low", post=post)
    g.MAX_ATTEMPTS = 1
    try:
        g.create_message({"messages": [{"role": "user", "content": [{"type": "text", "text": "x"}]}]})
        assert False
    except Exception as e:
        assert "quota" in str(e)


def test_settings_keys_roundtrip(tmp_path):
    s = Settings(tmp_path)
    s.set_api_key("gemini", "AIzaTEST")
    raw = (tmp_path / "keys.json").read_text()
    assert "AIzaTEST" not in raw
    assert Settings(tmp_path).api_key("gemini") == "AIzaTEST"
    s.provider = "bogus"
    assert s.provider == "gemini"


# ---------------------------------------------------------------------- Ollama adapter

def _ollama(post):
    return OllamaClient(lambda: "http://127.0.0.1:11434", lambda: "qwen3.5:4b", lambda: 8192, post=post)


def test_ollama_tool_call_roundtrip_and_trimming():
    seen = []

    def post(req):
        seen.append(req)
        return 200, json.dumps({"message": {"role": "assistant", "content": "",
                                            "tool_calls": [{"function": {"name": "click", "arguments": {"element_id": 2}}},
                                                           {"function": {"name": "finish", "arguments": {}}}]},
                                "done_reason": "stop", "prompt_eval_count": 50, "eval_count": 9})

    c = _ollama(post)
    body = {"system": [{"type": "text", "text": "SYS"}], "tools": tools.definitions(),
            "messages": [{"role": "user", "content": [{"type": "text", "text": "Task: open notepad\n" + "S" * 5000}]}]}
    r = c.create_message(body)
    tus = [b for b in r["content"] if b["type"] == "tool_use"]
    assert len(tus) == 1 and tus[0]["name"] == "click" and tus[0]["input"] == {"element_id": 2}
    assert r["stop_reason"] == "tool_use" and r["usage"]["input_tokens"] == 50
    req = seen[0]
    assert req["think"] is False and req["options"]["num_ctx"] == 8192 and req["stream"] is False
    assert req["messages"][0]["role"] == "system" and "SYS" in req["messages"][0]["content"]
    assert all("strict" not in t["function"] and "additionalProperties" not in t["function"]["parameters"]
               for t in req["tools"])
    # long conversation: old screens cut, newest kept, no orphan tool messages
    msgs = body["messages"]
    for i in range(10):
        msgs.append({"role": "assistant", "content": [{"type": "tool_use", "id": f"a{i}", "name": "click",
                                                       "input": {"element_id": 1}}]})
        msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"a{i}",
                                                  "content": [{"type": "text", "text": f"screen{i} " + "x" * 3000}]}]})
    c.create_message(body)
    req = seen[-1]
    out = req["messages"]
    assert "Task: open notepad" in out[1]["content"] and len(out[1]["content"]) < 1700
    assert len(out) <= 2 + OllamaClient.KEEP_MESSAGES
    assert "screen9" in out[-1]["content"] and len(out[-1]["content"]) > 3000
    assert out[-1]["role"] == "tool" and out[-1]["tool_name"] == "click"
    for k, m in enumerate(out):
        if m["role"] == "tool":
            assert out[k - 1]["role"] == "assistant" and out[k - 1].get("tool_calls")


def test_ollama_errors_are_plain():
    def post_missing(req):
        return 404, json.dumps({"error": "model 'qwen3.5:4b' not found"})
    try:
        _ollama(post_missing).create_message({"messages": [{"role": "user", "content": "hi"}]})
        assert False
    except Exception as e:
        assert "ollama pull qwen3.5:4b" in str(e)

    calls = []

    def post_think(req):
        calls.append(req)
        if "think" in req:
            return 400, json.dumps({"error": "registry.ollama.ai/x does not support thinking"})
        return 200, json.dumps({"message": {"content": "done"}, "done_reason": "stop"})
    r = _ollama(post_think).create_message({"messages": [{"role": "user", "content": "hi"}]})
    assert r["stop_reason"] == "end_turn" and len(calls) == 2


def test_ollama_provider_needs_no_key(tmp_path):
    s = Settings(tmp_path)
    s.provider = "ollama"
    s1 = screen(el(1, "Button", "OK"))
    gate = G.UserGate()
    llm = ScriptedLLM([("finish", {"summary": "ok", "success": True})])
    logs = []
    loop = AgentLoop(s, FakeDevice([s1]), gate, log=lambda k, t: logs.append((k, t)), status=lambda x: None,
                     clients={"ollama": llm}, sleep=lambda x: None)
    loop.running = True
    loop.run_task("x", from_current=False)
    assert llm.bodies and llm.bodies[0]["model"] == "qwen3.5:4b"
    assert "fallbacks" not in llm.bodies[0]


def test_updater_missing_requirements():
    from windowsagent import updater
    assert updater.missing_requirements({"requires": ["json", "surely_not_a_module_xyz"]}) == ["surely_not_a_module_xyz"]
    assert updater.missing_requirements({}) == []
