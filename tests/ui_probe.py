"""CI only (Windows): can a see-through WebView2 window show REAL blur of what is behind it?
Puts a colourful Tk window behind a frameless transparent pywebview window, tries:
  A) transparent only, B) + Win10-style acrylic accent, C) + Win11 DWM acrylic backdrop,
and saves a screenshot of each, plus memory use. Prints a short report."""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
report = {"windows": sys.getwindowsversion()._asdict() if hasattr(sys.getwindowsversion(), "_asdict") else str(sys.getwindowsversion())}

BG = r'''
import tkinter as tk
r = tk.Tk(); r.attributes("-fullscreen", True); r.configure(bg="black")
c = tk.Canvas(r, highlightthickness=0); c.pack(fill="both", expand=True)
w, h = r.winfo_screenwidth(), r.winfo_screenheight()
cols = ["#e03131","#f08c00","#ffd43b","#2f9e44","#1c7ed6","#7048e8","#c2255c"]
for i in range(0, w, 60):
    c.create_rectangle(i, 0, i + 60, h, fill=cols[(i // 60) % len(cols)], width=0)
for y in range(40, h, 90):
    c.create_text(w // 2, y, text="SHARP TEXT BEHIND THE GLASS  0123456789", fill="white", font=("Segoe UI", 26, "bold"))
r.mainloop()
'''
bg = subprocess.Popen([sys.executable, "-c", BG])
time.sleep(4)

import webview  # noqa: E402
from PIL import ImageGrab  # noqa: E402

HTML = """<html><body style="margin:0;background:transparent;font-family:Segoe UI;color:white">
<div style="margin:0;height:100vh;border-radius:24px;background:rgba(20,22,36,.35);border:1px solid rgba(255,255,255,.3);
display:flex;align-items:center;justify-content:center;font-size:22px">Glass probe window</div></body></html>"""

user32 = ctypes.windll.user32
dwm = ctypes.windll.dwmapi


class ACCENT(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint), ("AnimationId", ctypes.c_int)]


class WCAD(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]


def accent(hwnd, state, color=0x30201418):
    a = ACCENT(state, 2, color, 0)
    d = WCAD(19, ctypes.cast(ctypes.pointer(a), ctypes.c_void_p), ctypes.sizeof(a))
    return bool(user32.SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(d)))


def backdrop(hwnd, kind):
    v = ctypes.c_int(kind)
    return dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 38, ctypes.byref(v), 4)


def mem_mb(names):
    total = 0
    txt = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    for line in txt.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if parts and parts[0].lower() in names:
            total += int("".join(ch for ch in parts[-1] if ch.isdigit()) or 0)
    return round(total / 1024, 1)


def grab(name, rect):
    img = ImageGrab.grab(bbox=rect, all_screens=True)
    img.save(out / f"probe-{name}.png")
    # sharpness score: mean abs horizontal difference (blur makes it small)
    g = img.convert("L")
    px = g.load()
    w, h = g.size
    diff = sum(abs(px[x, y] - px[x + 1, y]) for y in range(h // 4, h * 3 // 4, 3) for x in range(w - 1)) / max(1, (w - 1) * len(range(h // 4, h * 3 // 4, 3)))
    return round(diff, 2)


def run(window):
    try:
        time.sleep(4)
        hwnd = user32.FindWindowW(None, "glassprobe")
        report["hwnd"] = hwnd
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        rect = (r.left + 20, r.top + 20, r.right - 20, r.bottom - 20)
        report["A_transparent_sharpness"] = grab("A-transparent", rect)
        report["B_accent_ok"] = accent(hwnd, 4)  # ACCENT_ENABLE_ACRYLICBLURBEHIND
        time.sleep(2)
        report["B_acrylic_accent_sharpness"] = grab("B-accent-acrylic", rect)
        report["B2_accent_ok"] = accent(hwnd, 3)  # ACCENT_ENABLE_BLURBEHIND (Win10 1809 era)
        time.sleep(2)
        report["B2_blurbehind_sharpness"] = grab("B2-accent-blur", rect)
        accent(hwnd, 0)
        report["C_backdrop_hr"] = backdrop(hwnd, 3)  # DWMSBT_TRANSIENTWINDOW (acrylic)
        time.sleep(2)
        report["C_dwm_acrylic_sharpness"] = grab("C-dwm-acrylic", rect)
        report["mem_python_mb"] = mem_mb({"python.exe"})
        report["mem_webview2_mb"] = mem_mb({"msedgewebview2.exe"})
    except Exception as e:  # noqa: BLE001
        report["error"] = repr(e)
    finally:
        window.destroy()


try:
    import wx
    import wx.html2
    report["wx_edge_backend"] = bool(wx.html2.WebView.IsBackendAvailable(wx.html2.WebViewBackendEdge))
except Exception as e:  # noqa: BLE001
    report["wx_edge_backend"] = repr(e)

w = webview.create_window("glassprobe", html=HTML, width=640, height=360, x=360, y=200,
                          frameless=True, transparent=True, on_top=True)
t0 = time.time()
webview.start(run, w, gui="edgechromium")
report["pywebview_version"] = getattr(webview, "__version__", "?")
report["seconds"] = round(time.time() - t0, 1)
bg.kill()
print("PROBE", json.dumps(report))
