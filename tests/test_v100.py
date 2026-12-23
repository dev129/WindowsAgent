"""1.0: shorter screen text, check after typing, lessons from failed steps, known topics."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_core import FakeDevice, ScriptedLLM, screen, settings  # noqa: E402
from test_core import el as _el  # noqa: E402

from windowsagent import VERSION, known, lessons, tools  # noqa: E402
from windowsagent import gate as G  # noqa: E402
from windowsagent.agent import AgentLoop  # noqa: E402
from windowsagent.screen import LIST_RUN_MAX  # noqa: E402


def el(i, ctype, name="", rect=None, **kw):
    e = _el(i, ctype, name, **kw)
    if rect:
        e.rect = rect
    return e


class TypingDevice(FakeDevice):
    def type_text(self, e, text, enter):
        ok = super().type_text(e, text, enter)
        self.i += 1
        return ok


def test_version_is_1_0():
    assert VERSION == "1.0.0"


def big_screen():
    els, i = [], 1
    for n in range(30):  # a video page: each card is a link with the same title as a Text inside it
        x = 10 + (n % 5) * 300
        y = 100 + (n // 5) * 120
        title = f"Video number {n} about GATE preparation strategy and the full syllabus explained in Hindi"
        els.append(el(i, "Link", title, rect=(x, y, x + 280, y + 100))); i += 1
        els.append(el(i, "Text", title, rect=(x + 5, y + 5, x + 270, y + 40))); i += 1
        els.append(el(i, "Text", "1.2M views", rect=(x + 5, y + 50, x + 100, y + 70))); i += 1
    for n in range(80):
        els.append(el(i, "ListItem", f"Comment {n}", rect=(10, 900 + n * 20, 600, 918 + n * 20))); i += 1
    els.append(el(i, "Text", "Footer", rect=(5000, 5000, 5100, 5020)))  # outside the window
    return screen(*els, process="chrome.exe", url="https://www.youtube.com/")


def test_screen_text_is_shorter_but_keeps_every_button(monkeypatch):
    s = big_screen()
    short = s.to_prompt_text()
    import windowsagent.screen as S
    monkeypatch.setattr(S, "compact_lines", lambda scr, items: ([ln for _, ln in items], 0))
    full = s.to_prompt_text()
    assert len(short) < 0.75 * len(full), (len(short), len(full))
    for e in s.elements:
        if e.ctype == "Link":
            assert f"[{e.id}] Link" in short
    assert "Footer" not in short and "more rows like these" in short
    assert short.count("ListItem") == LIST_RUN_MAX


def test_focused_and_editable_are_never_dropped():
    s = screen(el(1, "Button", "Search", rect=(0, 0, 100, 40)), el(2, "Text", "Search", rect=(5, 5, 90, 35)),
               el(3, "Edit", "q", editable=True, rect=(5000, 5000, 5100, 5040)))
    t = s.to_prompt_text()
    assert '[1] Button "Search"' in t and "[2] Text" not in t and "[3] Edit" in t


def run(tmp_path, screens, calls, lessons_store=None, st=None):
    gate = G.UserGate()
    gate.on_wait = lambda k, m, s: threading.Timer(0.01, lambda: gate.press(G.STOP)).start()
    dev = TypingDevice(screens)
    llm = ScriptedLLM(calls)
    logs = []
    loop = AgentLoop(st or settings(tmp_path), dev, gate, log=lambda k, t: logs.append((k, t)), status=lambda s: None,
                     clients={"claude": llm, "gemini": llm}, sleep=lambda s: None)
    loop.lessons = lessons_store
    loop.running = True
    loop.run_task("do it", from_current=False)
    return dev, llm, logs


def tool_results(llm):
    return json.dumps([b for m in llm.bodies[-1]["messages"] if m["role"] == "user" for b in m["content"]
                       if b.get("type") == "tool_result"])


def test_check_after_typing_says_when_text_is_missing(tmp_path):
    a = screen(el(1, "Edit", "Search", editable=True, patterns=frozenset({"value"})))
    b = screen(el(1, "Edit", "Search", value="something else", editable=True, patterns=frozenset({"value"})))
    dev, llm, _ = run(tmp_path, [a, b], [("type_text", {"element_id": 1, "text": "gate 2027", "press_enter": False}),
                                         ("finish", {"summary": "ok", "success": True})])
    assert "doesn't show the typed text" in tool_results(llm)


def test_check_after_typing_confirms(tmp_path):
    a = screen(el(1, "Edit", "Search", editable=True, patterns=frozenset({"value"})))
    b = screen(el(1, "Edit", "Search", value="gate 2027", editable=True, patterns=frozenset({"value"})))
    dev, llm, _ = run(tmp_path, [a, b], [("type_text", {"element_id": 1, "text": "gate 2027", "press_enter": False}),
                                         ("finish", {"summary": "ok", "success": True})])
    assert "the text is in [1] now" in tool_results(llm)


def test_failed_step_becomes_a_lesson_and_comes_back_next_time(tmp_path):
    store = lessons.Lessons(tmp_path / "lessons.json")
    a = screen(el(1, "Button", "Export"), process="excel.exe")
    run(tmp_path, [a], [("click", {"element_id": 9, "button": "left", "double": False}),
                        ("finish", {"summary": "x", "success": False})], store)
    assert store.for_app("excel") and "click failed before" in store.for_app("excel")[0]
    store2 = lessons.Lessons(tmp_path / "lessons.json")  # survives a restart
    dev, llm, _ = run(tmp_path, [a], [("finish", {"summary": "ok", "success": True})], store2)
    assert "Lessons from earlier tries in this app" in json.dumps(llm.bodies[0])


def test_lessons_skip_denials_and_secrets(tmp_path):
    store = lessons.Lessons(tmp_path / "l.json")
    assert lessons.make_lesson("type_text", 'Edit "Password"', "Could not type") is None
    assert store.add("chrome", None) is False
    for n in range(30):
        store.add("chrome", f"lesson {n}")
    assert len(store.data["chrome"]) == lessons.MAX_PER_APP


def test_known_topics_reach_the_prompt(tmp_path):
    st = settings(tmp_path)
    st.known_topics = "Python\nGit basics, Linux"
    text, added = known.add(st.known_topics, "Docker")
    assert added and known.parse(text) == ["Python", "Git basics", "Linux", "Docker"]
    assert known.add(text, "my otp 1234")[1] is False
    st.known_topics = text
    dev, llm, _ = run(tmp_path, [screen()], [("finish", {"summary": "ok", "success": True})], st=st)
    assert "already knows these well" in json.dumps(llm.bodies[0]["system"]) and "Docker" in json.dumps(llm.bodies[0]["system"])


def test_prompt_has_the_1_0_work_rules():
    assert "what \"done\" looks like" in tools.SYSTEM_PROMPT


def test_0_12_sees_1_0_as_newer():
    from windowsagent import updater
    assert updater._v("1.0.0") > updater._v("0.12.0") > updater._v("0.11.0")


def test_real_window_clutter_is_left_out():
    s = screen(el(1, "Pane", "System32", rect=(0, 0, 1600, 900)), el(2, "Group", "View Modes", rect=(10, 800, 200, 820)),
               el(3, "Button", "Minimize Settings", rect=(1400, 2, 1440, 30)), el(4, "Button", "Close tab", rect=(300, 2, 330, 30)),
               el(5, "Link", "Homepage", value="https://github.com/explore?ref=top#x", rect=(10, 100, 80, 120)),
               el(6, "Document", "Page", focused=True, rect=(0, 80, 1600, 900)), title="Settings")
    t = s.to_prompt_text()
    assert "Pane" not in t and "View Modes" not in t and "Minimize" not in t
    assert '"Close tab"' in t and 'value="github.com/explore"' in t and "[6] Document" in t
