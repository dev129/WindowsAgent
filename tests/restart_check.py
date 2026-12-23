"""CI only: what happens on his laptop after an auto-update, end to end, with the real apps.
1. A real older portable Rovy starts in the tray (like start-up with Windows).
2. It finds the published update, installs it and restarts itself.
3. Then he clicks Rovy in the Start menu.
Prints every pythonw.exe process, Rovy's windows and logs at each point, and checks that exactly one
Rovy runs the new version with a window he can see.
  python tests/restart_check.py OLD_PORTABLE_ZIP_URL FOLDER_NAME [UPDATE_URL]"""
import ctypes
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from ctypes import wintypes
from pathlib import Path

url, folder = sys.argv[1], sys.argv[2]
root = Path(tempfile.mkdtemp(prefix="rovy-rt-"))
appdata = root / "appdata"
appdata.mkdir()
zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(url).read())).extractall(root)
app = root / folder
pyw = app / "python" / "pythonw.exe"
env = dict(os.environ, APPDATA=str(appdata))
start_version = None
if len(sys.argv) > 3:  # where this old Rovy looks for updates (the staged new version)
    (appdata / "Rovy").mkdir()
    (appdata / "Rovy" / "settings.json").write_text(json.dumps({"update_url": sys.argv[3]}), "utf-8")
user32 = ctypes.WinDLL("user32")


def procs():
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | "
                          "Select-Object ProcessId,ParentProcessId,CreationDate,CommandLine | ConvertTo-Json -Compress"],
                         capture_output=True, text=True).stdout.strip()
    if not out:
        return []
    d = json.loads(out)
    return d if isinstance(d, list) else [d]


def windows(pids):
    found = []
    cb_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(h, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value in pids:
            n = user32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(h, buf, n + 1)
            if buf.value:
                found.append((pid.value, buf.value, bool(user32.IsWindowVisible(h))))
        return True
    user32.EnumWindows(cb_t(cb), 0)
    return found


def version():
    t = (app / "app" / "windowsagent" / "__init__.py").read_text("utf-8")
    return t.split('VERSION = "')[1].split('"')[0]


def report(label):
    ps = procs()
    pids = {int(p["ProcessId"]) for p in ps}
    print(f"--- {label}: app version on disk {version()}")
    for p in ps:
        print("  PROC", p["ProcessId"], "parent", p["ParentProcessId"], (p.get("CommandLine") or "")[-90:])
    for w in windows(pids):
        print("  WIN", w)
    for log in [f for name in ("Rovy", "Friday") if (appdata / name).exists() for f in sorted((appdata / name).glob("*.log"))]:
        print("  LOG", log.name, log.read_text("utf-8", "replace")[-1500:])
    return ps, windows(pids)


start_version = version()
print("start old version", start_version)
subprocess.Popen([str(pyw), str(app / "app" / "run.pyw"), "--background"], env=env, cwd=str(app / "app"))
t0 = time.time()
while time.time() - t0 < 120:
    time.sleep(5)
    ps, ws = report(f"t+{int(time.time() - t0)}s")
    if time.time() - t0 > 40 and version() != start_version:
        break
time.sleep(15)
ps, ws = report("after update + restart")
running_after_update = len(ps)
print("He clicks Rovy in the Start menu")
subprocess.Popen([str(pyw), str(app / "app" / "run.pyw")], env=env, cwd=str(app / "app"))
time.sleep(12)
ps, ws = report("after Start menu click")
visible = [w for w in ws if w[2] and w[1] in ("Rovy", "Friday")]  # 0.12: the app is called Friday
res = {"from": start_version, "version": version(), "processes_after_update": running_after_update, "processes_now": len(ps),
       "visible_rovy_windows": visible}
print("RESTART_RESULT", json.dumps(res))
try:
    from PIL import ImageGrab
    shots = Path("shots")
    shots.mkdir(exist_ok=True)
    ImageGrab.grab(all_screens=True).save(shots / f"restart-{folder}.png")
except Exception as ex:  # noqa: BLE001
    print("no screenshot", ex)
for p in procs():
    subprocess.run(["taskkill", "/F", "/PID", str(p["ProcessId"])], capture_output=True)
ok = (res["version"] != start_version and res["processes_after_update"] == 1 and res["processes_now"] == 1
      and len(visible) == 1)  # 0.9: one window, not the setup steps and the Home side by side
print("RESTART OK" if ok else "RESTART PROBLEM")
sys.exit(0 if ok else 1)
