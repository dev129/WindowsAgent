"""CI only: starts the real app with a throw-away %APPDATA%, saves screenshots of the chat window
(light + dark) and two Settings tabs, then checks the Start menu shortcut was made."""
import os
import sys
import tempfile
from pathlib import Path

out = Path(sys.argv[1]).resolve()
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="wa-appdata-")
os.environ["WINDOWSAGENT_SHOTS"] = str(out)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from windowsagent.gui import main  # noqa: E402

main()
shots = sorted(p.name for p in out.glob("*.png"))
print("screenshots:", shots)
lnk = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "WindowsAgent.lnk"
print("start menu shortcut:", lnk.exists(), lnk)
assert len(shots) == 4, "screenshots missing"
assert lnk.exists(), "Start menu shortcut not made"
print("UI SHOTS OK")
