"""CI only: wx frame + wx.html2 Edge WebView with transparent background + Windows blur.
Checks: transparent background supported, JS->Python message bridge, screenshot."""
import ctypes
import json
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

import wx
import wx.html2 as H

out = Path(sys.argv[1]).resolve(); out.mkdir(parents=True, exist_ok=True)
rep = {}
BG = r'''
import tkinter as tk
r = tk.Tk(); r.attributes("-fullscreen", True)
c = tk.Canvas(r, highlightthickness=0); c.pack(fill="both", expand=True)
w, h = r.winfo_screenwidth(), r.winfo_screenheight()
cols = ["#e03131","#f08c00","#ffd43b","#2f9e44","#1c7ed6","#7048e8","#c2255c"]
for i in range(0, w, 60): c.create_rectangle(i, 0, i + 60, h, fill=cols[(i // 60) % len(cols)], width=0)
for y in range(40, h, 90): c.create_text(w // 2, y, text="SHARP TEXT BEHIND", fill="white", font=("Segoe UI", 26, "bold"))
r.mainloop()
'''
bg = subprocess.Popen([sys.executable, "-c", BG]); time.sleep(3)
HTML = """<html><body style="margin:0;background:transparent;font-family:Segoe UI;color:white">
<div id=b style="height:100vh;border-radius:24px;background:rgba(20,22,36,.35);display:flex;align-items:center;justify-content:center;font-size:22px">wx glass probe</div>
<script>window.rovy && window.rovy.postMessage(JSON.stringify({hello:1}));</script></body></html>"""

user32 = ctypes.windll.user32
class ACCENT(ctypes.Structure):
    _fields_ = [("s", ctypes.c_int), ("f", ctypes.c_int), ("c", ctypes.c_uint), ("a", ctypes.c_int)]
class WCAD(ctypes.Structure):
    _fields_ = [("at", ctypes.c_int), ("d", ctypes.c_void_p), ("n", ctypes.c_size_t)]
def accent(h, s):
    a = ACCENT(s, 2, 0x01000000, 0); d = WCAD(19, ctypes.cast(ctypes.pointer(a), ctypes.c_void_p), ctypes.sizeof(a))
    return bool(user32.SetWindowCompositionAttribute(wintypes.HWND(h), ctypes.byref(d)))

app = wx.App(False)
f = wx.Frame(None, title="wxglass", pos=(360, 200), size=(640, 360), style=wx.FRAME_NO_TASKBAR | wx.STAY_ON_TOP | wx.BORDER_NONE)
f.SetBackgroundColour(wx.BLACK)
rep["edge"] = H.WebView.IsBackendAvailable(H.WebViewBackendEdge)
wv = H.WebView.New(H.WebViewBackendEdge)
rep["has_transparent_api"] = hasattr(wv, "IsTransparentBackgroundSupported")
try:
    rep["transparent_supported"] = bool(wv.IsTransparentBackgroundSupported())
    wv.SetBackgroundColour(wx.TransparentColour)
except Exception as e:  # noqa: BLE001
    rep["transparent_err"] = repr(e)
wv.Create(f, size=(640, 360))
s = wx.BoxSizer(); s.Add(wv, 1, wx.EXPAND); f.SetSizer(s)
msgs = []
EV_MSG = getattr(H, "EVT_WEBVIEW_SCRIPT_MESSAGE_RECEIVED", None) or wx.PyEventBinder(H.wxEVT_WEBVIEW_SCRIPT_MESSAGE_RECEIVED)
EV_CREATED = getattr(H, "EVT_WEBVIEW_CREATED", None) or wx.PyEventBinder(H.wxEVT_WEBVIEW_CREATED)
rep["wx_events"] = [n for n in dir(H) if "EVT" in n]
wv.Bind(EV_MSG, lambda e: msgs.append(e.GetString()))
wv.Bind(EV_CREATED, lambda e: rep.__setitem__("bridge_added", wv.AddScriptMessageHandler("rovy")))
f.Show()
rep["accent"] = accent(f.GetHandle(), 3)

def grab(name):
    from PIL import ImageGrab
    r = f.GetScreenRect()
    img = ImageGrab.grab(bbox=(r.x + 20, r.y + 20, r.x + r.width - 20, r.y + r.height - 20), all_screens=True)
    img.save(out / f"probe2-{name}.png")
    px = img.convert("RGB").resize((8, 1)).getdata()
    return [list(p) for p in px]

def step1():
    wv.SetPage(HTML, "")
    wx.CallLater(3000, step2)
def step2():
    rep["colours_blur"] = grab("wx-transparent-blur")
    accent(f.GetHandle(), 0)
    wx.CallLater(1500, step3)
def step3():
    rep["colours_noblur"] = grab("wx-transparent-noblur")
    rep["messages"] = msgs
    rep["webview_version"] = wv.GetBackendVersionInfo().ToString() if hasattr(wv, "GetBackendVersionInfo") else "?"
    print("PROBE2", json.dumps(rep)); bg.kill(); f.Destroy()
wx.CallLater(2500, step1)
app.MainLoop()
