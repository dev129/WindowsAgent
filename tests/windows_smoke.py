"""Real-Windows smoke test (CI on windows-latest, or by hand): opens Notepad, reads it with UI
Automation, types Hindi + English into it, reads the text back. No AI calls, no keys needed."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windowsagent import winapi as W  # noqa: E402
from windowsagent.uia import WindowsDevice  # noqa: E402


def main():
    assert os.name == "nt"
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # CI console is cp1252
    W.set_dpi_aware()
    p = subprocess.Popen(["notepad.exe"])
    time.sleep(3)
    dev = WindowsDevice()
    box = {}

    def run():
        dev.thread_init()
        wins = dev.list_windows()
        print("windows:", wins[:5])
        np = [w for w in wins if "notepad" in w[2]]
        assert np, "Notepad window not found"
        dev.switch_window(np[0][0])
        s = dev.snapshot()
        print(s.to_prompt_text()[:2000])
        edit = [e for e in s.elements if e.editable]
        assert edit, "no editable element in Notepad"
        typed = dev.type_text(edit[0], "namaste नमस्ते 123", False)
        f = dev.focused_element()
        print("typed:", typed, "focused after:", f and (f.ctype, f.name, f.editable))
        assert typed
        time.sleep(0.5)
        s2 = dev.snapshot()
        txt = s2.to_prompt_text()
        print(txt[:2000])
        box["ok"] = "नमस्ते" in txt or "namaste" in txt
        box["apps"] = dev.find_app("notepad")
        # 0.3.0: window layout on a real window
        from windowsagent.layouts import WindowArranger
        arr = WindowArranger(W.LayoutBackend())
        msg = arr.arrange(["notepad"], "left")
        time.sleep(0.5)
        h = arr.last[0]
        l, t_, r, b = W.rect(h)
        wl, wt, wr, wb = W.work_area(h)
        print("layout:", msg, (l, t_, r, b), "work:", (wl, wt, wr, wb))
        box["layout"] = abs(l - wl) <= 16 and abs((r - l) - (wr - wl) // 2) <= 24
        print("undo:", arr.undo())

    t = threading.Thread(target=run)
    t.start()
    t.join(120)
    p.kill()
    print("find_app(notepad):", box.get("apps"))
    assert box.get("ok"), "typed text not read back"
    assert box.get("layout"), "notepad was not placed on the left half"
    print("SMOKE OK")


if __name__ == "__main__":
    main()
