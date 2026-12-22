"""0.10: the six Freefall ideas (background mode, faster first look, guide mode, per-app notes,
"again", timing log). Platform-independent."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_core import FakeDevice, ScriptedLLM, el, screen, settings  # noqa: E402

from windowsagent import VERSION, actmode, appnotes, guide, timing, webui  # noqa: E402
from windowsagent import gate as G  # noqa: E402
from windowsagent import instant as I  # noqa: E402
from windowsagent.agent import AgentLoop  # noqa: E402
from windowsagent.config import Settings  # noqa: E402
from windowsagent.diagnose import Env, run as diag_run  # noqa: E402


# ---------------------------------------------------------------------- 1. background mode

def test_click_plan():
    pats = frozenset({"invoke"})
    assert actmode.click_plan(pats, "left", False, "background") == "pattern"
    assert actmode.click_plan(frozenset({"toggle"}), "left", False, "background") == "pattern"
    assert actmode.click_plan(frozenset({"value"}), "left", False, "background") == "mouse"
    assert actmode.click_plan(pats, "right", False, "background") == "mouse"
    assert actmode.click_plan(pats, "left", True, "background") == "mouse"
    assert actmode.click_plan(pats, "left", False, "drive") == "mouse"
    assert actmode.click_plan(pats, "left", False, "background", retry=True) == "mouse"
    assert actmode.click_plan(pats, "left", False, "nonsense") == "pattern"  # unknown -> default background


def test_type_plan():
    base = dict(mode="background", patterns=frozenset({"value"}), ctype="Edit", editable=True, secret=False,
                process="notepad.exe", text="hello", enter=False)
    assert actmode.type_plan(**base) == "value"
    for change in (dict(mode="drive"), dict(enter=True), dict(secret=True), dict(editable=False),
                   dict(patterns=frozenset()), dict(ctype="Document"), dict(process="chrome.exe"),
                   dict(process="MSEDGE.EXE"), dict(text="x" * 6000), dict(retry=True)):
        assert actmode.type_plan(**{**base, **change}) == "keys", change
    assert actmode.type_plan(**{**base, "ctype": "ComboBox"}) == "value"


def test_value_matches_and_keep_pointer():
    assert actmode.value_matches("a\nb", "a\r\nb")
    assert actmode.value_matches("abc", "abc  ")
    assert not actmode.value_matches("abc", "ab")
    assert not actmode.value_matches("abc", None)
    pos = [(5, 6)]
    with actmode.KeepPointer(True, lambda: pos[0], lambda x, y: pos.__setitem__(0, (x, y))):
        pos[0] = (900, 400)  # the real click moved it
    assert pos[0] == (5, 6)
    pos = [(5, 6)]
    with actmode.KeepPointer(False, lambda: pos[0], lambda x, y: pos.__setitem__(0, (x, y))):
        pos[0] = (900, 400)
    assert pos[0] == (900, 400)  # drive mode: left where the click was


def test_prefetch_usable():
    s = object()
    pre = (100.0, 7, "Inbox - Gmail", (0, 0, 10, 10), s)
    assert actmode.prefetch_usable(pre, 105.0, 7, "Inbox - Gmail", (0, 0, 10, 10))
    assert not actmode.prefetch_usable(pre, 125.0, 7, "Inbox - Gmail", (0, 0, 10, 10))  # too old
    assert not actmode.prefetch_usable(pre, 105.0, 8, "Inbox - Gmail", (0, 0, 10, 10))  # other window
    assert not actmode.prefetch_usable(pre, 105.0, 7, "Inbox (1) - Gmail", (0, 0, 10, 10))  # changed
    assert not actmode.prefetch_usable(pre, 105.0, 7, "Inbox - Gmail", (0, 0, 20, 10))  # resized
    assert not actmode.prefetch_usable(None, 105.0, 7, "x", (0, 0, 1, 1))


def test_settings_defaults_and_save(tmp_path):
    st = Settings(tmp_path)
    assert st.act_mode == "background" and st.guide_auto is True and st.app_notes == ""
    st.act_mode = "weird"
    assert st.act_mode == "background"
    webui.apply(st, {"act_mode": "drive", "guide_auto": False, "app_notes": "Excel: dates are DD-MM-YYYY"})
    st2 = Settings(tmp_path)
    assert st2.act_mode == "drive" and st2.guide_auto is False and st2.app_notes.startswith("Excel:")
    keys = {f["key"]: f for f in webui.schema(st2, {"timing": "Last 1 task(s): …"})}
    assert keys["act_mode"]["section"] == "apps" and keys["act_mode"]["value"] == "drive"
    assert keys["timing_status"]["value"].startswith("Last 1")
    assert ("apps", "Apps & speed") in webui.SECTIONS


class BgDevice(FakeDevice):
    """A device that, like uia.WindowsDevice, has mode / retry / last_how."""

    def __init__(self, screens):
        super().__init__(screens)
        self.mode, self.retry, self.last_how, self.retries = "drive", False, "", []

    def click(self, e, button, double):
        self.retries.append(self.retry)
        self.last_how = "pattern" if (actmode.click_plan(e.patterns, button, double, self.mode, self.retry)
                                      == "pattern") else "mouse"
        self.actions.append(("click", e.id))
        return True  # the window doesn't change


def _loop(tmp_path, dev, calls, st=None, guide_mode=False):
    st = st or settings(tmp_path)
    llm = ScriptedLLM(calls)
    logs, recs = [], []
    loop = AgentLoop(st, dev, G.UserGate(), log=lambda k, t: logs.append((k, t)), status=lambda s: None,
                     clients={"claude": llm, "gemini": llm}, sleep=lambda s: None)
    loop.on_timing = recs.append
    loop.running = True
    loop.guide = guide_mode
    loop.run_task("do it", from_current=False)
    return llm, logs, recs


def test_agent_sets_mode_and_retry_and_times_it(tmp_path):
    button = el(1, "Button", "Save", patterns=frozenset({"invoke"}))
    dev = BgDevice([screen(button)])
    llm, logs, recs = _loop(tmp_path, dev, [("click", {"element_id": 1}), ("click", {"element_id": 1}),
                                            ("finish", {"summary": "ok", "success": True})])
    assert dev.mode == "background"  # from Settings (default)
    assert dev.retries == [False, True]  # the same click on an unchanged window -> real mouse
    rec = recs[-1]
    assert rec["kind"] == "task" and rec["steps"] == 3 and rec["ok"] is True
    assert rec["how"] == {"pattern": 1, "mouse": 1}
    assert rec["first_action_ms"] is not None and "do it" not in json.dumps(rec)  # no task text
    # 2. change gate: the unchanged window went as one line the second time
    tool_results = [b for m in llm.bodies[-1]["messages"] if m["role"] == "user" for b in m["content"]
                    if b.get("type") == "tool_result"]
    texts = [json.dumps(r) for r in tool_results]
    assert "unchanged since the last screen" in texts[0] and "unchanged since the last screen" in texts[1]
    assert rec["unchanged"] == 2


def test_changed_window_is_sent_in_full(tmp_path):
    a = screen(el(1, "Button", "Next", patterns=frozenset({"invoke"})))
    b = screen(el(1, "Button", "Done", patterns=frozenset({"invoke"})))
    dev = FakeDevice([a, b])
    llm, logs, recs = _loop(tmp_path, dev, [("click", {"element_id": 1}), ("finish", {"summary": "ok", "success": True})])
    sent = json.dumps(llm.bodies[-1])
    assert "Done" in sent and "unchanged since" not in sent


# ---------------------------------------------------------------------- 3. guide mode

def test_guide_routing():
    yes = ["excel mein pivot table kaise banate hain", "how do I change the wallpaper in settings",
           "settings mein bluetooth kahan hai", "is window mein save button kahan hai", "guide: dark mode",
           "chrome mein bookmark kaise karu", "sikhao: whatsapp pe photo kaise bhejte"]
    no = ["pasta kaise banate hain", "chrome mein bookmark kaise karu, kar do", "how to learn python",
          "gmail kholo", "excel mein ye kar ke dikhao", "what is RAM"]
    for t in yes:
        assert guide.is_guide_ask(t), t
    for t in no:
        assert not guide.is_guide_ask(t), t
    assert guide.strip_force("guide: dark mode") == "dark mode"
    assert guide.strip_force("dark mode kaise karu") == "dark mode kaise karu"


def test_guide_offers_only_read_and_draw_and_refuses_acting(tmp_path):
    dev = FakeDevice([screen(el(1, "Button", "Save", patterns=frozenset({"invoke"})))])
    llm, logs, recs = _loop(tmp_path, dev, [("click", {"element_id": 1}), ("type_text", {"element_id": 1, "text": "x"}),
                                            ("finish", {"summary": "Save pe click karo", "success": True})],
                            guide_mode=True)
    assert dev.actions == []  # nothing was clicked or typed
    names = {t["name"] for t in llm.bodies[0]["tools"]}
    assert names == guide.TOOLS & names and "click" not in names and "draw_on_screen" in names
    assert "GUIDE MODE" in json.dumps(llm.bodies[0]["system"])
    assert "Refused: guide mode" in json.dumps(llm.bodies[-1]["messages"])
    assert recs[-1]["kind"] == "guide"


# ---------------------------------------------------------------------- 4. per-app notes

def test_notes_parse_and_caps():
    text = "Excel: dates are DD-MM-YYYY\n- excel: sheet 2 is the summary\nno colon line\nChrome:   new tab   always \n"
    n = appnotes.parse(text)
    assert n == {"excel": ["dates are DD-MM-YYYY", "sheet 2 is the summary"], "chrome": ["new tab always"]}
    many = "\n".join(f"app{i}: n" for i in range(15)) + "\n" + "\n".join(f"app0: m{i}" for i in range(9))
    n = appnotes.parse(many)
    assert len(n) == appnotes.MAX_APPS and len(n["app0"]) == appnotes.MAX_NOTES
    assert appnotes.counts(many)[0] == 10
    assert len(appnotes.parse("x: " + "a" * 500)["x"][0]) == appnotes.MAX_LEN


def test_notes_match():
    n = appnotes.parse("Excel: a\nGmail: b\nWhatsApp: c\nnotepad: d")
    assert appnotes.match(n, "Excel", "excel.exe") == "excel"
    assert appnotes.match(n, "Notepad", "notepad.exe") == "notepad"
    assert appnotes.match(n, "Google Chrome", "chrome.exe", "Inbox (3) - Gmail", "https://mail.google.com/") == "gmail"
    assert appnotes.match(n, "Whatsapp", "whatsapp.exe") == "whatsapp"
    assert appnotes.match(n, "Google Chrome", "chrome.exe", "Excel tips - Google Search", "") == "excel"
    assert appnotes.match(n, "File Explorer", "explorer.exe", "Gmail backups") is None  # not a browser
    assert appnotes.match(n, "Word", "winword.exe") is None


def test_notes_go_only_with_their_app(tmp_path):
    st = settings(tmp_path)
    st.app_notes = "notepad.exe: always save as UTF-8\nchrome: never close my tabs"
    a = screen(el(1, "Button", "Open", patterns=frozenset({"invoke"})))
    b = screen(el(1, "Button", "Reload"), process="chrome.exe", title="Example - Google Chrome", hwnd=2)
    dev = FakeDevice([a, b])
    llm, logs, recs = _loop(tmp_path, dev, [("click", {"element_id": 1}), ("read_screen", {}),
                                            ("finish", {"summary": "ok", "success": True})], st=st)
    first = json.dumps(llm.bodies[0]["messages"])
    assert "always save as UTF-8" in first and "never close my tabs" not in first
    later = json.dumps(llm.bodies[-1]["messages"])
    assert later.count("never close my tabs") == 1 and later.count("always save as UTF-8") == 1  # once each


# ---------------------------------------------------------------------- 5. again / thoda aur

class Sys:
    def __init__(self):
        self.done = []

    def media_key(self, key, times=1):
        self.done.append(("media", key, times))
        return True

    def scroll(self, d):
        self.done.append(("scroll", d))
        return True

    def keys(self, combo, focus):
        self.done.append(("keys", combo))
        return True


def _runner():
    clock = [1000.0]
    r = I.InstantRunner(Sys(), clock=lambda: clock[0])
    return r, clock


def test_again_repeats_last_quick_command():
    r, clock = _runner()
    assert "Phir se" not in (r.run(I.parse("volume badhao")) or "")
    assert r.run(I.parse("phir se")).startswith("Phir se")
    assert r.run(I.parse("thoda aur")).startswith("Thoda aur")
    assert r.sys.done.count(("media", "volumeup", 5)) == 3
    r.run(I.parse("zoom in karo")) if I.parse("zoom in karo") else r.run(I.InstantAction("keys", {"combo": "ctrl+plus", "say": "Text bada kar diya.", "focus": True}))
    r.run(I.parse("again"))
    assert r.sys.done[-1] == ("keys", "ctrl+plus") and r.sys.done[-2] == ("keys", "ctrl+plus")


def test_again_only_within_30_seconds_and_not_for_one_offs():
    r, clock = _runner()
    r.run(I.parse("next song"))
    clock[0] += 31
    assert "Dobara kya karun" in r.run(I.parse("again"))
    r.run(I.InstantAction("keys", {"combo": "ctrl+w", "say": "Tab band", "focus": True}))  # closing a tab: never repeated
    assert "Dobara kya karun" in r.run(I.parse("again"))


def test_thoda_aur_still_scrolls():
    r, clock = _runner()
    r.run(I.parse("scroll down"))
    r.run(I.parse("thoda aur"))
    r.run(I.parse("aur upar"))
    r.run(I.parse("phir se"))
    assert r.sys.done == [("scroll", "down"), ("scroll", "down"), ("scroll", "up"), ("scroll", "up")]


# ---------------------------------------------------------------------- 6. timing log

def test_timer_and_file(tmp_path):
    t = [0.0]
    tm = timing.TaskTimer(clock=lambda: t[0])
    tm.add("observe", 300)
    t[0] = 1.2
    tm.acted("value")
    tm.add("model", 900)
    tm.steps = 2
    t[0] = 3.0
    rec = tm.record("task", True, "gemini", "gemini-x")
    assert rec["first_action_ms"] == 1200 and rec["total_ms"] == 3000 and rec["observe_ms"] == 300
    assert rec["how"] == {"value": 1}
    f = tmp_path / "timings.jsonl"
    for i in range(timing.KEEP + 20):
        timing.append(f, {**rec, "i": i}, keep=timing.KEEP)
    recs = timing.load(f)
    assert len(recs) == timing.KEEP and recs[-1]["i"] == timing.KEEP + 19
    f.write_text(f.read_text() + "not json\n")
    assert len(timing.load(f)) == timing.KEEP
    s = timing.summary(recs)
    assert s["n"] == 10 and abs(s["first_s"] - 1.2) < 1e-9
    txt = timing.summary_text(s)
    assert txt.startswith("Last 10 task(s): first action 1.2 s") and "without moving your mouse" in txt
    assert timing.summary_text(timing.summary([])) == "No AI tasks timed yet."


def test_diagnose_shows_speed(tmp_path):
    checks = diag_run(Env(version="0.10.0", timing="Last 3 task(s): first action 2.0 s"))
    assert any(c.name == "Speed" and "first action 2.0 s" in c.detail for c in checks)


def test_version():
    assert VERSION == "0.11.0"


def test_gate_wait_is_not_counted_as_acting(tmp_path):
    """A send waits for his Allow; that time goes to 'wait', not 'act'."""
    import time as _t
    st = settings(tmp_path)
    st.act_mode = "drive"
    box = el(1, "Edit", "Type a message", editable=True, patterns=frozenset({"value"}))
    dev = FakeDevice([screen(box, process="whatsapp.exe", title="WhatsApp")])
    llm = ScriptedLLM([("type_text", {"element_id": 1, "text": "hi", "press_enter": True}),
                       ("finish", {"summary": "ok", "success": True})])
    gate = G.UserGate()
    gate.on_wait = lambda kind, msg, soft: threading.Timer(0.3, lambda: gate.press(G.ALLOW)).start()
    recs = []
    loop = AgentLoop(st, dev, gate, log=lambda k, t: None, status=lambda s: None,
                     clients={"claude": llm, "gemini": llm}, sleep=lambda s: None)
    loop.on_timing = recs.append
    loop.running = True
    loop.run_task("send hi", from_current=False)
    assert dev.actions and dev.actions[0][0] == "type"
    assert recs[-1]["wait_ms"] >= 250 and recs[-1]["act_ms"] < 250
    _t.sleep(0)
