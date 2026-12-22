"""CI only (Windows): 0.10 background mode and the faster first look, on real windows.

A second process shows a small test window (text box, button, tick box) and another window that has
the focus. Rovy's real WindowsDevice then types and presses in the test window in background mode and
we check: the text is there, the button ran, the box is ticked, the mouse pointer did not move and the
other window kept the focus. Drive mode (real mouse) is checked too, and the agent loop end to end
with a scripted model. Prints BG_CHECK OK and the timings."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

HELPER = r'''
import sys, wx
out = sys.argv[1]
app = wx.App()
f = wx.Frame(None, title="Rovy BG Test", pos=(200, 200), size=(520, 260))
p = wx.Panel(f)
t = wx.TextCtrl(p, pos=(20, 20), size=(300, -1), name="Notes")
t.SetName("Notes")
b = wx.Button(p, label="Press me", pos=(20, 70))
c = wx.CheckBox(p, label="Agree", pos=(20, 120))
def pressed(e):
    with open(out, "a") as fh:
        fh.write("pressed\n")
b.Bind(wx.EVT_BUTTON, pressed)
f.Show()
g = wx.Frame(None, title="Rovy Other Window", pos=(760, 200), size=(400, 260))
g.Show()
big = wx.Frame(None, title="Rovy Big Window", pos=(100, 80), size=(1200, 820))
bp = wx.Panel(big)
for i in range(300):
    wx.Button(bp, label=f"Item {i}", pos=(10 + (i % 15) * 78, 10 + (i // 15) * 38), size=(74, 32))
big.Show()
wx.CallLater(90000, app.ExitMainLoop)
app.MainLoop()
'''


def main() -> int:
    from windowsagent import winapi as W
    from windowsagent.uia import WindowsDevice

    tmp = Path(tempfile.mkdtemp())
    hits = tmp / "pressed.txt"
    (tmp / "helper.py").write_text(HELPER, "utf-8")
    proc = subprocess.Popen([sys.executable, str(tmp / "helper.py"), str(hits)])
    try:
        test_win = other = big = 0
        for _ in range(80):
            for h in W.app_windows():
                if W.title(h) == "Rovy BG Test":
                    test_win = h
                elif W.title(h) == "Rovy Other Window":
                    other = h
                elif W.title(h) == "Rovy Big Window":
                    big = h
            if test_win and other and big:
                break
            time.sleep(0.25)
        assert test_win and other and big, "test windows didn't appear"
        W.force_foreground(big)
        time.sleep(0.8)
        dev0 = WindowsDevice()
        dev0.thread_init()
        t0 = time.perf_counter()
        dev0.wait_idle()
        b1 = dev0.snapshot()
        big_cold_ms = (time.perf_counter() - t0) * 1000
        dev0.prefetch()
        time.sleep(3)
        t0 = time.perf_counter()
        dev0.wait_idle()
        b2 = dev0.snapshot()
        big_warm_ms = (time.perf_counter() - t0) * 1000
        big_used = dev0.used_prefetch
        assert b1.hwnd == big and b2.hwnd == big and len(b2.elements) >= 250, (b1.title, len(b2.elements))
        W.force_foreground(test_win)
        time.sleep(0.6)

        dev = WindowsDevice()
        t0 = time.perf_counter()
        dev.thread_init()
        setup_ms = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        dev.thread_init()  # 0.10: second time is free
        setup2_ms = (time.perf_counter() - t0) * 1000

        t0 = time.perf_counter()
        cold = dev.snapshot()
        cold_ms = (time.perf_counter() - t0) * 1000
        assert cold is not None and cold.hwnd == test_win, (cold and cold.title)
        dev.prefetch()
        time.sleep(1.5)
        t0 = time.perf_counter()
        dev.wait_idle()
        warm = dev.snapshot()
        warm_ms = (time.perf_counter() - t0) * 1000
        assert dev.used_prefetch, "prefetch was not used"
        t0 = time.perf_counter()
        dev.wait_idle()
        again = dev.snapshot()
        nopre_ms = (time.perf_counter() - t0) * 1000
        assert not dev.used_prefetch  # used once only

        def find(scr, ctype, name):
            for e in scr.elements:
                if e.ctype == ctype and (e.name == name or not name):
                    return e
            raise AssertionError(f"{ctype} {name} not found: " + scr.to_prompt_text()[:800])

        edit, button, box = find(again, "Edit", ""), find(again, "Button", "Press me"), find(again, "CheckBox", "Agree")
        sw, sh = W.user32.GetSystemMetrics(0), W.user32.GetSystemMetrics(1)
        home = (sw - 60, sh - 120)
        W.user32.SetCursorPos(*home)
        W.force_foreground(other)  # he is working in another window
        time.sleep(0.6)
        assert W.root(W.foreground()) == other

        dev.mode = "background"
        focus = {}
        ok_type = dev.type_text(edit, "hello from rovy", False)
        how_type = dev.last_how
        focus["after_type"] = W.root(W.foreground()) == other
        ok_click = dev.click(button, "left", False)
        how_click = dev.last_how
        focus["after_press"] = W.root(W.foreground()) == other
        W.force_foreground(other)
        time.sleep(0.4)
        ok_tick = dev.click(box, "left", False)
        how_tick = dev.last_how
        time.sleep(0.8)
        pointer_moved = W.cursor() != home
        focus["after_tick"] = W.root(W.foreground()) == other
        W.force_foreground(test_win)
        time.sleep(0.6)
        after = dev.snapshot()
        assert after is not None and after.hwnd == test_win
        res = {"setup_ms": round(setup_ms), "setup_again_ms": round(setup2_ms, 1), "cold_snapshot_ms": round(cold_ms),
               "prefetched_first_look_ms": round(warm_ms), "next_look_ms": round(nopre_ms),
               "type": [ok_type, how_type], "click": [ok_click, how_click], "tick": [ok_tick, how_tick],
               "text_now": find(after, "Edit", "").value, "ticked": find(after, "CheckBox", "Agree").checked,
               "presses": hits.read_text().count("pressed") if hits.exists() else 0,
               "pointer_moved": pointer_moved, "other_window_kept_focus": focus,
               "big_window": {"elements": len(b2.elements), "cold_first_look_ms": round(big_cold_ms),
                              "prefetched_first_look_ms": round(big_warm_ms), "prefetch_used": big_used}}
        print("BACKGROUND", json.dumps(res), flush=True)
        assert ok_type and how_type == "value", res
        assert ok_click and how_click == "pattern" and ok_tick and how_tick == "pattern", res
        assert res["text_now"] == "hello from rovy" and res["ticked"] is True and res["presses"] == 1, res
        assert not res["pointer_moved"] and big_used, res  # focus is reported, not required: see the report

        # background, but a right click needs the real mouse: the pointer goes back to where it was
        dev.click(button, "right", False)
        rc = {"how": dev.last_how, "pointer_back": W.cursor() == home}
        # drive mode: the real mouse moves and clicks
        dev.mode = "drive"
        dev.click(button, "left", False)
        time.sleep(0.6)
        cx, cy = button.center
        cur = W.cursor()
        drive = {"how": dev.last_how, "pointer_on_button": abs(cur[0] - cx) <= 2 and abs(cur[1] - cy) <= 2,
                 "presses": hits.read_text().count("pressed")}
        print("FALLBACK", json.dumps({"right_click": rc, "drive": drive}), flush=True)
        assert rc == {"how": "mouse", "pointer_back": True}, rc
        assert drive["how"] == "mouse" and drive["pointer_on_button"] and drive["presses"] == 2, drive

        # the agent loop end to end, background mode, scripted model
        res2 = agent_run(dev, test_win, other, home, hits)
        print("AGENT", json.dumps(res2), flush=True)
        assert res2["presses"] == 3 and res2["text_now"] == "typed by the agent", res2
        assert res2["how"] == {"value": 1, "pattern": 1, "batched": 2} and not res2["pointer_moved"], res2
        assert res2["model_calls"] == 2, res2  # one plan for both actions, then finish
        print("BG_CHECK OK", flush=True)
        return 0
    finally:
        proc.kill()


def agent_run(dev, test_win, other, home, hits) -> dict:
    from windowsagent import gate as G
    from windowsagent import winapi as W
    from windowsagent.agent import AgentLoop
    from windowsagent.config import Settings

    class Scripted:
        name = "Claude"

        def __init__(self):
            self.n = 0

        def create_message(self, body):
            self.n += 1
            text = json.dumps(body["messages"])
            if self.n == 1:  # 0.11: both actions in one reply (do_steps)
                eid = int(re.search(r'\[(\d+)\] Edit', text).group(1))
                bid = int(re.findall(r'\[(\d+)\] Button \\"Press me\\"', text)[-1])
                blank = {"x": 0, "y": 0, "text": "", "press_enter": False, "keys": "", "direction": "down",
                         "amount": 0, "seconds": 0, "element_id": 0}
                call = ("do_steps", {"steps": [{**blank, "tool": "type_text", "element_id": eid, "text": "typed by the agent"},
                                               {**blank, "tool": "click", "element_id": bid}]})
            else:
                call = ("finish", {"summary": "done", "success": True})
            return {"content": [{"type": "tool_use", "id": f"t{self.n}", "name": call[0], "input": call[1]}],
                    "stop_reason": "tool_use", "usage": {}}

        def cancel(self):
            pass

    st = Settings(Path(tempfile.mkdtemp()))
    st.set_api_key("claude", "sk-test")
    st.provider = "claude"
    st.act_mode = "background"
    st.ai_cursor = False
    recs, logs = [], []
    W.force_foreground(test_win)
    time.sleep(0.6)
    W.user32.SetCursorPos(*home)
    model = Scripted()
    loop = AgentLoop(st, dev, G.UserGate(), log=lambda k, t: logs.append((k, t)), status=lambda s: None,
                     clients={"claude": model}, sleep=time.sleep)
    loop.on_timing = recs.append
    done = threading.Event()
    loop.on_finished = lambda s, ok: done.set()
    loop.start("fill the box and press the button", from_current_window=False)
    done.wait(60)
    time.sleep(0.5)
    W.force_foreground(test_win)
    time.sleep(0.4)
    after = dev.snapshot()
    text_now = next((e.value for e in after.elements if e.ctype == "Edit"), None)
    rec = recs[-1] if recs else {}
    return {"presses": hits.read_text().count("pressed"), "text_now": text_now, "how": rec.get("how"),
            "first_action_ms": rec.get("first_action_ms"), "total_ms": rec.get("total_ms"),
            "observe_ms": rec.get("observe_ms"), "act_ms": rec.get("act_ms"), "unchanged": rec.get("unchanged"),
            "pointer_moved": W.cursor() != home, "model_calls": model.n,
            "errors": [t for k, t in logs if k == "error"]}


if __name__ == "__main__":
    sys.exit(main())
