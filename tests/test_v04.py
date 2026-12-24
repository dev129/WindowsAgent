"""0.4.0: video features (window commands, site grid, drawing, look at screen, follow-up voice,
any language, speed mode, custom instructions)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from test_core import el, screen  # noqa: E402
from test_jarvis import NOW, FakeLayoutBackend, FakeSystem, _loop  # noqa: E402
from windowsagent import apps, gate as G, instant as I, overlay, tools, voice as V  # noqa: E402
from windowsagent.layouts import WindowArranger, next_monitor_rect  # noqa: E402

P = lambda t: I.parse(t, NOW)  # noqa: E731


@pytest.mark.parametrize("text,kind,args", [
    ("text bada karo", "keys", {"combo": "ctrl+plus"}),
    ("zoom out", "keys", {"combo": "ctrl+minus"}),
    ("zoom reset", "keys", {"combo": "ctrl+0"}),
    ("is window ka screenshot lo", "window_shot", {}),
    ("maps, weather, youtube aur gmail grid mein kholo", "grid", {"urls": [
        "https://maps.google.com", "https://www.google.com/search?q=weather", "https://www.youtube.com",
        "https://mail.google.com"]}),
    ("open youtube and github in separate windows", "grid", {"urls": ["https://www.youtube.com", "https://github.com"]}),
    ("chrome ko dusri screen pe bhejo", "window", {"action": "next_monitor", "name": "chrome"}),
    ("move notepad to the other monitor", "window", {"action": "next_monitor", "name": "notepad"}),
    ("dusri screen pe bhejo", "window", {"action": "next_monitor", "name": ""}),
    ("chrome minimize karo", "window", {"action": "minimize", "name": "chrome"}),
    ("window wapas lao", "window", {"action": "restore", "name": "window"}),
    ("notepad band karo", "window", {"action": "close", "name": "notepad"}),
    ("close this window", "window", {"action": "close", "name": ""}),
    ("drawing hatao", "clear_drawing", {}),
])
def test_new_instant_parse(text, kind, args):
    a = P(text)
    assert a is not None and a.kind == kind
    for k, v in args.items():
        assert a.args[k] == v


@pytest.mark.parametrize("text", ["tab band karo", "sab minimize karo", "closed tab wapas lao"])
def test_old_commands_still_win(text):
    assert P(text).kind == "keys"


@pytest.mark.parametrize("text", ["wifi band karo", "laptop band karo", "band karo", "music band karo",
                                  "bank aur youtube grid mein kholo", "youtube grid mein kholo"])
def test_new_instant_negatives(text):
    assert P(text) is None


class MonBackend(FakeLayoutBackend):
    def __init__(self, mons):
        super().__init__()
        self.mons = mons
        self.calls = []

    def monitors(self):
        return self.mons

    def work_area(self, h):
        l, t, r, b = self.rects[h]
        return next((m for m in self.mons if m[0] <= l < m[2]), self.mons[0])

    def minimize(self, h):
        self.calls.append(("min", h))
        return True

    def restore(self, h):
        self.calls.append(("restore", h))
        return True

    def close(self, h):
        self.calls.append(("close", h))
        return True


def test_window_actions_and_monitors():
    b = MonBackend([(0, 0, 1920, 1040), (1920, 0, 3200, 760)])
    a = WindowArranger(b)
    assert "minimize" in a.window_action("minimize", "")
    assert b.calls[-1] == ("min", 1)  # front window
    assert a.window_action("restore", "ye window") and b.calls[-1] == ("restore", 1)  # last minimized
    a.window_action("close", "notepad")
    assert b.calls[-1] == ("close", 2)
    assert a.window_action("close", "bitwarden") is None  # credential app never touched -> AI loop says so
    assert a.window_action("minimize", "photoshop") is None
    assert "screen 2" in a.window_action("next_monitor", "notepad")
    assert b.placed[-1] == (2, 1987, 73, 400, 292)
    assert "screen 2" in a.window_action("next_monitor", "paint")
    assert b.placed[-2][0] == 4 and b.placed[-2][1] >= 1920
    assert b.placed[-1] == (4, "max")  # was maximized: maximized again on the other screen
    a.undo()
    assert MonBackend([(0, 0, 100, 100)]).monitors() and "ek hi screen" in WindowArranger(
        MonBackend([(0, 0, 1920, 1040)])).window_action("next_monitor", "")


def test_next_monitor_rect_clamps():
    assert next_monitor_rect((1500, 900, 1900, 1030), (0, 0, 1920, 1040), (1920, 0, 2560, 480)) == (2420, 415, 133, 60)
    assert next_monitor_rect((0, 0, 1920, 1040), (0, 0, 1920, 1040), (1920, 0, 3840, 1080)) == (1920, 0, 1920, 1080)


def test_open_grid():
    b = FakeLayoutBackend()
    a = WindowArranger(b)
    t = [0.0]
    opened = []

    def open_window(url):
        opened.append(url)
        h = 100 + len(opened)
        b.wins.insert(0, (h, url + " - Google Chrome", "chrome.exe"))
        b.rects[h] = (0, 0, 10, 10)
        return True

    def sleep(s):
        t[0] += s

    msg = a.open_grid(open_window, ["https://a.com", "https://b.com", "https://c.com", "https://d.com"], sleep, lambda: t[0])
    assert "tile" in msg and len(opened) == 4
    placed = {p[0]: p[1:] for p in b.placed}
    assert placed[101] == (0, 0, 960, 520) and placed[104] == (960, 520, 960, 520)  # first site top-left

    b2 = FakeLayoutBackend()
    msg = WindowArranger(b2).open_grid(lambda u: True, ["https://a.com", "https://b.com"], sleep, lambda: t[0])
    assert "tabs" in msg  # browser didn't make new windows
    assert "2 se 4" in a.open_grid(open_window, ["https://a.com"], sleep, lambda: t[0])


def test_instant_runner_window_grid_shot():
    class Sys(FakeSystem):
        def open_new_window(self, url):
            self.calls.append(("newwin", url))
            return True

        def window_screenshot(self):
            return r"C:\Users\me\Pictures\WindowsAgent\window-1.png"

        def open_file(self, p):
            self.calls.append(("open", p))
            return True

        def clear_drawing(self):
            self.calls.append(("clear",))

    s = Sys()
    b = FakeLayoutBackend()
    r = I.InstantRunner(s, WindowArranger(b), now=lambda: NOW, sleep=lambda x: None, clock=iter(range(1000)).__next__)
    assert "Screenshot save" in r.run(P("is window ka screenshot lo")) and s.calls[-1][0] == "open"
    assert r.run(P("drawing hatao")) == "Drawing hata di."
    r.run(P("youtube aur github grid mein kholo"))
    assert ("newwin", "https://github.com") in s.calls
    r.sys.windows = []
    a = I.InstantAction("grid", {"urls": ["https://netbanking.hdfcbank.com", "https://youtube.com"]})
    assert "khud kholo" in r.run(a)


def test_overlay_resolve():
    sc = screen(el(1, "Button", "Save"), el(2, "Edit", "Name")).finalize()
    shapes, problems = overlay.resolve([
        {"kind": "box", "element_id": 1, "x": 0, "y": 0, "text": "", "color": "red"},
        {"kind": "label", "element_id": 2, "x": 0, "y": 0, "text": "Naam yahan", "color": "blue"},
        {"kind": "note", "element_id": 0, "x": 800, "y": 450, "text": "card 4111 1111 1111 1111", "color": "yellow"},
        {"kind": "arrow", "element_id": 9, "x": 0, "y": 0, "text": "", "color": "red"},
        {"kind": "label", "element_id": 1, "x": 0, "y": 0, "text": "", "color": "red"},
        {"kind": "laser", "element_id": 1, "x": 0, "y": 0, "text": "", "color": "red"},
        {"kind": "tick", "element_id": 0, "x": 5000, "y": 10, "text": "", "color": "green"},
    ], sc)
    assert [s.kind for s in shapes] == ["box", "label", "note"]
    assert shapes[0].l == 80 and shapes[1].color == overlay.COLORS["blue"]
    assert "4111" not in shapes[2].text  # secrets masked on screen too
    assert len(problems) == 4
    x, y = sc.to_screen(800, 450)
    assert overlay.bounds(shapes, pad=0) == (80, 100, x + 30, y + 18)
    assert overlay.resolve("nope", sc) == ([], ["items must be a list"])


class FakeOverlay:
    def __init__(self):
        self.shown, self.cleared = [], 0

    def show(self, shapes):
        self.shown.append(shapes)

    def clear(self):
        self.cleared += 1


def test_agent_screen_tools(tmp_path):
    ov = FakeOverlay()
    b = MonBackend([(0, 0, 1920, 1040)])
    calls = [("draw_on_screen", {"items": [{"kind": "box", "element_id": 1, "x": 0, "y": 0, "text": "Yahan", "color": "green"}]}),
             ("look_at_screen", {"question": "kitne views"}),
             ("window_action", {"app": "notepad", "action": "close"}),   # denied
             ("window_action", {"app": "chrome", "action": "minimize"}),
             ("window_action", {"app": "photoshop", "action": "minimize"}),
             ("open_sites_grid", {"urls": "https://netbanking.hdfcbank.com, https://youtube.com"}),
             ("clear_drawing", {}),
             ("finish", {"summary": "ok", "success": True})]
    s, loop, dev, llm, logs, waits = _loop(tmp_path, calls, answers=[G.DENY], overlay=ov, arranger=WindowArranger(b))
    dev.capture = lambda sc: "SU1BR0U="
    loop.running = True
    loop.run_task("dikhao kahan click karna hai", from_current=False)
    results = [m for m in llm.bodies[-1]["messages"] if m["role"] == "user"][1:]
    texts = [r["content"][0]["content"][0]["text"] for r in results]
    assert texts[0].startswith("Drew 1 item") and ov.shown[0][0].kind == "box"
    assert texts[1].startswith("Screenshot of the target window")
    # 1.0.2: the screenshot goes with the call right after it; later calls drop old screenshots
    at_look = [m for m in llm.bodies[2]["messages"] if m["role"] == "user"][1:]
    assert at_look[1]["content"][0]["content"][1]["type"] == "image"
    assert all(c["type"] != "image" for c in results[1]["content"][0]["content"])
    assert "did not approve" in texts[2] and ("close", 2) not in b.calls
    assert "minimize" in texts[3] and ("min", 1) in b.calls
    assert "No open window" in texts[4]
    assert "banking" in texts[5]
    assert ov.cleared >= 2  # window_action is input: drawing hidden first; plus clear_drawing
    names = {t["name"] for t in llm.bodies[0]["tools"]}
    assert {"draw_on_screen", "look_at_screen", "window_action", "open_sites_grid"} <= names


def test_speed_custom_language(tmp_path):
    s, loop, *_ = _loop(tmp_path, [("finish", {"summary": "ok", "success": True})])
    assert len(loop.system_blocks()) == 2 and loop.system_blocks()[1]["text"] == tools.language_rule("hinglish")
    s.speed, s.custom_instructions, s.reply_language = "fast", "  Hamesha Chrome use karo.  ", "auto"
    t = loop.system_blocks()[1]["text"]
    assert tools.SPEED_RULE in t and "Hamesha Chrome use karo." in t and "same language" in t
    want = "minimal" if s.provider == "gemini" else "low"  # 1.0.1: fast mode = minimal thinking
    assert s.effective_effort == "minimal" and loop.request_body([])["output_config"]["effort"] == want
    s.speed, s.effort = "default", "high"
    assert s.effective_effort == "high"
    s.speed, s.follow_up_s = "turbo", 99
    assert s.speed == "default" and s.follow_up_s == 20
    s.custom_instructions = "x" * 5000
    assert len(s.custom_instructions) == 2000


def test_stt_prompts():
    gv = V.GeminiVoice(lambda: "k", lambda: "m", lambda: "t", lambda: "v")
    normal = gv.stt_body(b"RIFF")["contents"][0]["parts"][0]["text"]
    follow = gv.stt_body(b"RIFF", follow_up=True)["contents"][0]["parts"][0]["text"]
    assert "Kannada" in normal and "talking to each other" not in normal
    assert "talking to each other" in follow and follow.startswith(normal)
    sent = []

    def post(url, key, body):
        sent.append(body)
        return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": "<none>"}]}}]})

    gv.post = post
    assert gv.transcribe(b"RIFF", follow_up=True) == ""
    assert "talking to each other" in sent[0]["contents"][0]["parts"][0]["text"]


def test_speaker_idle():
    sp = V.Speaker(None, lambda: False, play_wav=lambda b: None, sapi_say=lambda t: None)
    assert sp.idle()


def test_browser_command_helpers():
    assert apps.exe_from_command('"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" --single-argument %1') == \
        "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
    assert apps.exe_from_command("C:\\Tools\\brave.exe -- %1") == "C:\\Tools\\brave.exe"
    assert apps.new_window_args("C:\\x\\firefox.exe", "https://a.com") == ["C:\\x\\firefox.exe", "-new-window", "https://a.com"]
    assert apps.new_window_args("C:\\x\\msedge.exe", "https://a.com")[1] == "--new-window"
    assert apps.open_new_window("file:///etc/passwd") is False
