"""0.12: Rovy is now Friday (repo dev129/open-friday)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windowsagent import APP_NAME, VERSION, config as C, updater, voice as V  # noqa: E402
from windowsagent import diagnose as D, instant as I  # noqa: E402


def test_name_and_version():
    assert APP_NAME == "Friday" and VERSION == "0.12.0"


def test_rovy_folder_is_copied_to_friday(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "WindowsAgent").mkdir()
    (tmp_path / "WindowsAgent" / "settings.json").write_text('{"schema": 7}')
    rovy = tmp_path / "Rovy"
    (rovy / "skills").mkdir(parents=True)
    (rovy / "settings.json").write_text(json.dumps({"schema": 7, "wake_phrases": C.R7_WAKE, "accent": "teal"}))
    (rovy / "history.json").write_text("[]")
    d = C.app_dir()
    assert d == tmp_path / "Friday" and (d / "history.json").exists() and (d / "migrated_from_rovy.txt").exists()
    assert rovy.exists()  # the old folder stays as a backup
    st = C.Settings(d)
    assert st.wake_phrases == ["friday", "hi rovy", "hey rovy", "ok rovy"] and st.accent == "teal"
    assert C.app_dir() == d


def test_fresh_and_custom_wake_words(tmp_path):
    assert C.Settings(tmp_path / "a").wake_phrases == ["friday"]
    b = tmp_path / "b"
    b.mkdir()
    (b / "settings.json").write_text('{"schema": 7, "wake_phrases": "suno dost"}')
    assert C.Settings(b).wake_phrases == ["suno dost"]  # his own words without "rovy" stay


def test_wake_word_friday_and_decoys():
    assert V.wake_accept("friday", 0.9, ["friday", "hi rovy"], False)
    assert V.wake_accept("friday stop", 0.9, ["friday"], True)  # stop works over a video
    assert not V.wake_accept("this friday", 0.95, ["friday"], False)
    assert V.wake_accept("hi rovy", 0.9, ["friday", "hi rovy"], False)  # old words still work
    for d in ("this friday", "next friday", "black friday", "friday night"):
        assert d in V.DECOYS


def test_updates_come_from_open_friday_with_old_name_as_fallback():
    assert C.DEFAULT_UPDATE_URLS[0] == "https://raw.githubusercontent.com/dev129/open-friday/main/dist/latest.json"
    assert "https://raw.githubusercontent.com/dev129/WindowsAgent/main/dist/latest.json" in C.DEFAULT_UPDATE_URLS
    names = ["Rovy/app/run.pyw", "Rovy/python/python.exe"]
    assert updater.zip_top(names) == "Rovy/"  # the portable zip keeps its Rovy/ folder so 0.11 can update to it
    updater.check_zip_names(names)


def test_old_and_new_names_in_commands():
    assert D.is_diagnose_ask("Friday, check-up") and D.is_diagnose_ask("rovy diagnose")
    assert I.parse("good morning friday").kind == "brief" and I.parse("good morning rovy").kind == "brief"
