"""CI only: starts the real app with a throw-away %APPDATA% over a colourful background, saves
screenshots of the real windows (0.7.0: type bar after a real Alt+Space, admin Allow card, "hi rovy" pill, main window with History), then
checks the Start menu shortcut and the tray icon.
  python tests/ui_shots.py OUT glass   (see-through look; ROVY_NO_BLUR=1 because the CI desktop
                                        shows blur as plain grey)
  python tests/ui_shots.py OUT solid   (Fast / solid look)"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

out = Path(sys.argv[1]).resolve()
mode = sys.argv[2] if len(sys.argv) > 2 else "glass"
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="rovy-appdata-")
os.environ["WINDOWSAGENT_SHOTS"] = str(out / mode)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BG = r'''
import tkinter as tk
r = tk.Tk(); r.attributes("-fullscreen", True)
c = tk.Canvas(r, highlightthickness=0, bg="#101531"); c.pack(fill="both", expand=True)
w, h = r.winfo_screenwidth(), r.winfo_screenheight()
cols = ["#364fc7", "#5f3dc4", "#862e9c", "#a61e4d", "#0b7285", "#2b8a3e", "#e67700"]
for i in range(0, w, 90): c.create_rectangle(i, 0, i + 90, h, fill=cols[(i // 90) % len(cols)], width=0)
c.create_rectangle(60, 60, w // 2, h - 120, fill="#f8f9fa", width=0)
for k, y in enumerate(range(90, h - 160, 34)):
    c.create_text(90, y, anchor="w", text=("Placement drive 2027 notes: aptitude, DSA, ML round " * 2)[: 40 + k % 9 * 3],
                  fill="#212529", font=("Segoe UI", 15))
r.mainloop()
'''
bg = subprocess.Popen([sys.executable, "-c", BG])
time.sleep(3)

from windowsagent.config import Settings, app_dir  # noqa: E402

st = Settings(app_dir())
st.ui_style = "glass" if mode in ("glass", "safe") else "solid"
st.safe_drawing = mode == "safe"  # 0.9 CI: the fallback for a window that draws black (no GPU drawing)
st.theme = "dark"
if mode == "glass":
    os.environ["ROVY_NO_BLUR"] = "1"
    os.environ["ROVY_FORCE_GLASS"] = "1"

from windowsagent.gui import main  # noqa: E402

try:
    main()
finally:
    bg.kill()
for log in ("errors.log", "crash.log", "webui-error.log"):
    f = Path(os.environ["APPDATA"]) / "Friday" / log
    if f.exists():
        print(f"---- {log}\n" + f.read_text("utf-8", "replace")[-4000:])
shots = sorted(p.name for p in (out / mode).glob("*.png"))
print("screenshots:", mode, shots)
lnk = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Friday.lnk"
print("start menu shortcut:", lnk.exists(), lnk)
assert len(shots) == 15, "screenshots missing"
assert lnk.exists(), "Start menu shortcut not made"
print("UI SHOTS OK", mode)
