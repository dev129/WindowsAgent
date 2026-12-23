import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("ci_gate", Path(__file__).resolve().parent.parent / "build" / "ci_gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def _repo(tmp_path, ver, served=None, staging=None, zip_=False):
    (tmp_path / "windowsagent").mkdir()
    (tmp_path / "windowsagent" / "__init__.py").write_text(f'APP_NAME = "Friday"\nVERSION = "{ver}"\n')
    (tmp_path / "dist").mkdir()
    if served:
        (tmp_path / "dist" / "latest.json").write_text(json.dumps({"version": served}))
    if staging:
        (tmp_path / "dist" / "staging-latest.json").write_text(json.dumps({"version": staging}))
    if zip_:
        (tmp_path / "dist" / f"Friday-{ver}-portable.zip").write_bytes(b"x")
    gate.ROOT = tmp_path


def test_update_waits_for_new_version(tmp_path):
    _repo(tmp_path, "1.0.0", served="0.12.0")
    assert gate.check("update")[0] is False


def test_update_uses_staging_first(tmp_path):
    _repo(tmp_path, "1.0.0", served="0.12.0", staging="1.0.0")
    assert gate.check("update")[0] is True


def test_installer_needs_zip(tmp_path):
    _repo(tmp_path, "1.0.0")
    assert gate.check("installer")[0] is False
    (tmp_path / "dist" / "Friday-1.0.0-portable.zip").write_bytes(b"x")
    assert gate.check("installer")[0] is True
