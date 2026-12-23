"""Builds the portable Windows zip on any OS (no Windows needed):

  Rovy/
    Start Friday.cmd              double-click to run
    python/                     embedded CPython 3.13 (NuGet "python" package) + libraries
    app/run.pyw, app/windowsagent/
    README.txt

Also writes the small app-only zip + latest.json used by the in-app updater.

Usage: python build/make_portable.py --nupkg py.nupkg --wheels wheels/ --msvc msvc_runtime.whl --out dist/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from windowsagent import VERSION  # noqa: E402

REPO_RAW = "https://raw.githubusercontent.com/dev129/open-friday/main/dist"  # public repo, dist/ folder
PACKAGES = ["anthropic", "anyio", "annotated_types", "docstring_parser", "h11", "httpcore2", "httpx2", "idna",
            "jiter", "opentelemetry_api", "pydantic", "pydantic_core", "sniffio", "truststore",
            "typing_extensions", "typing_inspection", "comtypes", "mss", "pillow", "wxpython",
            "sounddevice", "cffi", "pycparser"]
REQUIRES = ["sounddevice"]  # modules the app needs from the bundled Python (updater checks these)
MSVC_DLLS = ["msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll",
             "msvcp140_atomic_wait.dll", "msvcp140_codecvt_ids.dll", "concrt140.dll"]
DROP = ["include", "libs", "Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/ensurepip"]

CMD = '@echo off\r\nstart "" "%~dp0python\\pythonw.exe" "%~dp0app\\run.pyw"\r\n'
README = """Friday {v}
=========
1. Double-click "Start Friday.cmd".
   (If Windows SmartScreen says "Windows protected your PC": More info > Run anyway.)
2. Click Settings, paste your Gemini API key (aistudio.google.com/apikey), OK.
   For hands-free use: Settings > Voice > turn on "Wake word sunte raho".
3. Type or say what you want done ("Friday", or Ctrl+Alt+J, then speak).

Ctrl+Alt+Space  opens Friday from any app (closing the window keeps Friday in the tray;
                Quit is in the tray menu)
Ctrl+Alt+J      talk now (Hinglish is fine)
Ctrl+Alt+Q      stops the agent; so do Esc twice, moving the mouse, or "Friday stop"
Mouse to the top-left corner of the screen = emergency stop

Logins, passwords, OTPs and payments are always yours. The agent stops,
stops reading the screen and waits for you to press Continue.
Keys stay on this laptop, encrypted with your Windows login.
Keep this folder somewhere you own (Documents or Desktop), not Program Files.
"""


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nupkg", required=True)
    ap.add_argument("--wheels", required=True)
    ap.add_argument("--msvc", required=True)
    ap.add_argument("--out", default=str(ROOT / "dist"))
    a = ap.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="rovy-build-"))
    top = work / "Rovy"
    py = top / "python"

    # 1. Python
    with zipfile.ZipFile(a.nupkg) as z:
        for n in z.namelist():
            if n.startswith("tools/") and not n.endswith("/"):
                dest = py / n[len("tools/"):]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(n))
    for d in DROP:
        shutil.rmtree(py / d, ignore_errors=True)

    # 2. MSVC C++ runtime next to pythonw.exe (wxPython needs msvcp140.dll)
    with zipfile.ZipFile(a.msvc) as z:
        for n in z.namelist():
            base = n.rsplit("/", 1)[-1]
            if "/data/Scripts/" in n and base.lower() in MSVC_DLLS:
                (py / base).write_bytes(z.read(n))

    # 3. Libraries (Windows wheels, installed without running anything)
    wheels = []
    for pkg in PACKAGES:
        hits = sorted(Path(a.wheels).glob(f"{pkg}-*.whl"))
        if not hits:
            raise SystemExit(f"missing wheel for {pkg}")
        wheels.append(str(hits[-1]))
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--no-deps", "--no-index",
                    "--no-compile", "--only-binary=:all:", "--platform", "win_amd64", "--python-version", "3.13",
                    "--implementation", "cp", "--target", str(py / "Lib" / "site-packages"), *wheels], check=True)
    shutil.rmtree(py / "Lib" / "site-packages" / "bin", ignore_errors=True)

    # 4. App
    app = top / "app"
    shutil.copytree(ROOT / "windowsagent", app / "windowsagent",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(ROOT / "run.pyw", app / "run.pyw")
    (top / "Start Friday.cmd").write_bytes(CMD.encode("ascii"))
    (top / "README.txt").write_text(README.format(v=VERSION).replace("\n", "\r\n"), "utf-8")

    # 5. Zips
    full = out / f"Friday-{VERSION}-portable.zip"
    _zip(top, full, prefix="Rovy")
    appzip = out / f"Friday-app-{VERSION}.zip"
    _zip(app / "windowsagent", appzip, prefix="windowsagent")
    latest = {"version": VERSION, "requires": REQUIRES, "app_zip": f"{REPO_RAW}/{appzip.name}", "sha256": sha256(appzip),
              "portable_zip": f"{REPO_RAW}/{full.name}", "portable_sha256": sha256(full)}
    (out / "latest.json").write_text(json.dumps(latest, indent=2) + "\n", "utf-8")
    shutil.rmtree(work, ignore_errors=True)
    print(f"{full} ({full.stat().st_size / 1e6:.1f} MB)\n{appzip}\n{out / 'latest.json'}")


def _zip(src: Path, dest: Path, prefix: str) -> None:
    files = sorted(p for p in src.rglob("*") if p.is_file())
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in files:
            info = zipfile.ZipInfo(f"{prefix}/{f.relative_to(src).as_posix()}", (2026, 12, 12, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, f.read_bytes())


if __name__ == "__main__":
    main()
