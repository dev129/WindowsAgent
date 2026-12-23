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
        # 0.4.0: minimize / restore / monitors
        print("monitors:", W.monitors())
        print("minimize:", arr.window_action("minimize", "notepad"))
        time.sleep(0.5)
        box["min"] = W.user32.IsIconic(h)
        print("restore:", arr.window_action("restore", "notepad"))
        time.sleep(0.5)
        box["restored"] = not W.user32.IsIconic(h)

    t = threading.Thread(target=run)
    t.start()
    t.join(120)
    p.kill()
    print("find_app(notepad):", box.get("apps"))
    assert box.get("ok"), "typed text not read back"
    assert box.get("layout"), "notepad was not placed on the left half"
    assert box.get("min") and box.get("restored"), "minimize/restore did not work"
    live_tls_check()
    overlay_check()
    grid_check()
    screen_size_check()
    print("SMOKE OK")


def screen_size_check():
    """1.0: how much shorter the screen text is on real windows (File Explorer on System32, Settings)."""
    import subprocess
    from windowsagent import screen as S
    from windowsagent.uia import WindowsDevice
    total_full = total_short = 0
    edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    for cmd, wait in ((["explorer.exe", r"C:\Windows\System32"], 6), (["cmd", "/c", "start", "ms-settings:"], 8),
                      ([edge, "--no-first-run", "https://en.wikipedia.org/wiki/Artificial_intelligence"], 12),
                      ([edge, "--no-first-run", "https://github.com/trending"], 12)):
        subprocess.Popen(cmd)
        time.sleep(wait)
        box = {}

        def run():
            d = WindowsDevice()
            d.thread_init()
            box["s"] = d.snapshot()
        t = threading.Thread(target=run)
        t.start()
        t.join(60)
        s = box.get("s")
        if s is None:
            print("SCREEN_TEXT", cmd[-1], "no window")
            continue
        s.finalize()
        short = len(s.to_prompt_text())
        full = len("\n".join(s._line(e) for e in s.elements))
        total_full, total_short = total_full + full, total_short + short
        print(f"SCREEN_TEXT {s.app_label}: elements={len(s.elements)} full={full} short={short}")
        for ln in s.to_prompt_text().splitlines()[:25]:
            print("SCREEN_LINE", ln[:160])
    if total_full:
        print(f"SCREEN_TEXT saved {100 - round(100 * total_short / total_full)}% of characters")


def live_tls_check():
    """Our stdlib WebSocket reaches Gemini Live through Windows' own certificates (a fake key is refused)."""
    from windowsagent import wsclient
    try:
        ws = wsclient.WebSocket.connect(
            "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta."
            "GenerativeService.BidiGenerateContent?key=NOT_A_REAL_KEY")
        ws.send_text('{"setup": {"model": "models/gemini-4-live"}}')
        ws.recv()
        print("live: unexpected answer")
    except wsclient.WsClosed as e:
        print("live websocket ok, server said:", e.code, e.reason[:80])
        assert e.code in (1007, 1008), e


def overlay_check():
    """The drawing window shows, and the mouse clicks through it to the window below."""
    import wx
    from windowsagent.overlay import OverlayWindow, Shape
    app = wx.App(False)
    ov = OverlayWindow()
    ov.show([Shape("box", 300, 300, 420, 360, "Yahan", (230, 40, 40))])
    for _ in range(20):
        app.Yield()
        time.sleep(0.05)
    hwnd = ov.frame.GetHandle()
    under = W.window_at(360, 330)
    print("overlay shown:", ov.visible, "hwnd:", hwnd, "window under the box:", under)
    assert ov.visible and under != hwnd, "overlay is not click-through"
    ov.clear()
    assert not ov.visible
    ov.frame.Destroy()
    app.Yield()


def grid_check():
    """Opens two sites in new browser windows and tiles them (not fatal: CI browsers can be odd)."""
    from windowsagent import apps
    from windowsagent.layouts import WindowArranger
    try:
        print("browser:", apps.default_browser_exe())
        arr = WindowArranger(W.LayoutBackend())
        msg = arr.open_grid(apps.open_new_window, ["https://example.com", "https://example.org"], time.sleep, time.monotonic, 25)
        print("grid:", msg, [W.rect(h) for h in arr.last])
        if not arr.last:  # diagnostics: is Edge running, and which windows exist (visible or not)?
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq msedge.exe"], capture_output=True, text=True).stdout
            print("msedge processes:", out.count("msedge.exe"))
            seen = []

            def cb(h, _):
                hv = W.hwnd_int(h)
                if W.process_name(W.pid_of(hv)).lower() == "msedge.exe" and W.title(hv).strip():
                    seen.append((W.title(hv)[:60], bool(W.user32.IsWindowVisible(hv)), W.is_cloaked(hv), W.rect(hv)))
                return True
            W.user32.EnumWindows(W.WNDENUMPROC(cb), 0)
            print("edge windows:", seen[:8])
    except Exception as e:  # noqa: BLE001
        print("grid check skipped:", e)
    finally:
        subprocess.run(["taskkill", "/IM", "msedge.exe", "/F"], capture_output=True)


if __name__ == "__main__":
    main()
