"""Self-update: zip checks, the full-update download path, and (on Windows) the real folder swap."""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from windowsagent import updater as U  # noqa: E402

GOOD = ["WindowsAgent/README.txt", "WindowsAgent/app/run.pyw", "WindowsAgent/app/windowsagent/__init__.py",
        "WindowsAgent/python/python.exe"]


def make_zip(names, run_text="print('x')") -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in names:
            z.writestr(n, run_text if n.endswith("run.pyw") else "x")
    return b.getvalue()


def test_check_zip_names():
    U.check_zip_names(GOOD)
    U.check_zip_names([n.replace("WindowsAgent/", "Friday/", 1) for n in GOOD])
    for bad in (GOOD + ["WindowsAgent/../evil.exe"], GOOD + ["/abs"], GOOD + ["Other/x"],
                GOOD + ["WindowsAgent\\app\\x"], [n for n in GOOD if "python/" not in n],
                [n for n in GOOD if "run.pyw" not in n]):
        with pytest.raises(ValueError):
            U.check_zip_names(bad)


def test_versions_and_needs_full():
    assert U._v("0.10.0") > U._v("0.9.9") and U._v("v0.4.0") == (0, 4, 0)
    assert U.needs_full({"requires": ["surely_not_a_module_xyz"]})
    assert U.needs_full({"full": True}) and not U.needs_full({"requires": ["json"]})


def test_get_refuses_other_hosts():
    for url in ("http://raw.githubusercontent.com/x", "https://evil.example.com/x.zip", "file:///etc/passwd"):
        with pytest.raises(ValueError):
            U._get(url)


def test_swap_script_text(tmp_path):
    top = tmp_path / "WindowsAgent"
    s = U.swap_script(4242, top, tmp_path / "WindowsAgent.new")
    assert 'PID eq 4242' in s and f'move "{top}" "{top}.old"' in s
    assert f'move "{tmp_path / "WindowsAgent.new" / "WindowsAgent"}" "{top}"' in s
    assert s.count("run.pyw") == 2  # normal start + start after rollback
    assert "\r\n" in s


def test_prepare_full(tmp_path, monkeypatch):
    top = tmp_path / "WindowsAgent"
    top.mkdir()
    monkeypatch.setattr(U, "portable_root", lambda: top)
    monkeypatch.setattr(U.tempfile, "gettempdir", lambda: str(tmp_path))
    data = make_zip(GOOD)
    monkeypatch.setattr(U, "_get", lambda url, limit=0: data)
    info = {"portable_zip": "https://raw.githubusercontent.com/x/y.zip", "portable_sha256": "0" * 64}
    with pytest.raises(ValueError, match="checksum"):
        U.prepare_full(info)
    info["portable_sha256"] = hashlib.sha256(data).hexdigest()
    (tmp_path / "WindowsAgent.new" / "stale").mkdir(parents=True)
    script = U.prepare_full(info)
    assert script.exists() and "WindowsAgent.old" in script.read_text("utf-8")
    assert (tmp_path / "WindowsAgent.new" / "WindowsAgent" / "app" / "run.pyw").exists()
    assert not (tmp_path / "WindowsAgent.new" / "stale").exists()
    bad = make_zip(GOOD + ["WindowsAgent/../x"])
    monkeypatch.setattr(U, "_get", lambda url, limit=0: bad)
    with pytest.raises(ValueError):
        U.prepare_full({"portable_zip": "u", "portable_sha256": hashlib.sha256(bad).hexdigest()})


def _fake_portable(folder: Path, marker: Path, label: str) -> None:
    """A minimal portable folder: a copy of this Python plus a run.pyw that writes a marker file."""
    base = Path(sys.base_prefix)
    shutil.copytree(base, folder / "python", ignore=shutil.ignore_patterns(
        "site-packages", "test", "tests", "__pycache__", "idlelib", "tkinter", "tcl", "Doc", "include",
        "libs", "Scripts", "share", "turtledemo", "ensurepip", "venv"))
    (folder / "app").mkdir(parents=True)
    (folder / "app" / "run.pyw").write_text(f"open(r'{marker}', 'w').write('{label}')\n", "utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="runs the real Windows swap script")
def test_swap_script_on_windows(tmp_path):
    top, stage, marker = tmp_path / "WindowsAgent", tmp_path / "WindowsAgent.new", tmp_path / "started.txt"
    _fake_portable(top, marker, "old")
    _fake_portable(stage / "WindowsAgent", marker, "new")
    (top / "settings-not-here.txt").write_text("old file", "utf-8")
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    script = tmp_path / "update.cmd"
    script.write_text(U.swap_script(gone.pid, top, stage), "utf-8")
    r = subprocess.run(["cmd.exe", "/c", str(script)], cwd=str(tmp_path), timeout=120)
    assert r.returncode == 0
    for _ in range(100):
        if marker.exists():
            break
        time.sleep(0.2)
    assert marker.read_text() == "new"
    assert not (top / "settings-not-here.txt").exists()
    assert not stage.exists() and not top.with_name("WindowsAgent.old").exists()
    print("swap ok:", sorted(os.listdir(tmp_path)))
