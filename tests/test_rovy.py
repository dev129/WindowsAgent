"""0.6.0 Friday: rename + data move, glass logic, settings form, page messages (updated for 0.7.0)."""
import json
from pathlib import Path

from windowsagent import APP_NAME, VERSION, autostart, glass, webui
from windowsagent import config as C


def test_name_and_version():
    assert APP_NAME == "Friday" and VERSION.split(".")[0] >= "1"


def test_app_dir_copies_old_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    old = tmp_path / "WindowsAgent"
    (old / "skills" / "x").mkdir(parents=True)
    (old / "settings.json").write_text('{"provider": "gemini", "schema": 5, "wake_phrases": "hey jarvis, ok jarvis"}')
    C.Settings(old).set_api_key("gemini", "AIzaSecret")  # DPAPI on Windows, plain on Linux
    (old / "skills" / "x" / "SKILL.md").write_text("hi")
    d = C.app_dir()
    assert d == tmp_path / "Friday"
    assert (d / "skills" / "x" / "SKILL.md").read_text() == "hi"
    assert old.exists()  # backup stays
    st = C.Settings(d)
    assert st.api_key("gemini") == "AIzaSecret"
    assert st.wake_phrases_text == "friday, hi rovy, hey rovy, ok rovy"  # 0.12: friday added, old words kept
    assert C.app_dir() == d  # second call: no copy again


def test_app_dir_keeps_custom_wake_words(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "WindowsAgent").mkdir()
    (tmp_path / "WindowsAgent" / "settings.json").write_text('{"schema": 5, "wake_phrases": "suno dost"}')
    st = C.Settings(C.app_dir())
    assert st.wake_phrases_text == "suno dost"


def test_app_dir_fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert C.app_dir() == tmp_path / "Friday" and (tmp_path / "Friday").is_dir()
    assert C.Settings(C.app_dir()).wake_phrases == ["friday"]


def test_new_look_settings(tmp_path):
    st = C.Settings(tmp_path)
    assert (st.ui_style, st.glass_alpha, st.fast_on_battery, st.accent) == ("glass", 60, True, "indigo")
    st.ui_style, st.glass_alpha, st.accent = "weird", 500, "nope"
    assert (st.ui_style, st.glass_alpha, st.accent) == ("glass", 95, "indigo")


def test_want_glass_rules():
    assert glass.want_glass("glass", True, transparency=True, battery=False)
    assert not glass.want_glass("solid", True, transparency=True, battery=False)
    assert not glass.want_glass("glass", True, transparency=False, battery=False)
    assert not glass.want_glass("glass", True, transparency=True, battery=True)
    assert glass.want_glass("glass", False, transparency=True, battery=True)


def test_glass_calls_safe_off_windows():
    assert glass.apply(0, True, (100, 100), 10) == {"glass": False, "blur": False, "round": False}


class _Fake(C.Settings):
    pass


def test_schema_has_every_old_setting(tmp_path):
    st = C.Settings(tmp_path)
    f = webui.schema(st, {"autostart": False, "presets": [("files", "Files")], "version": "0.6.0"})
    keys = {x["key"] for x in f}
    old = {"provider", "key_gemini", "key_claude", "model_gemini", "model_claude", "model_ollama", "ollama_url", "num_ctx",
           "effort", "max_steps", "screenshots", "autostart", "auto_update", "extra_hard_sites",
           "voice_engine", "live_model", "live_barge_in", "voice_on", "voice_replies", "wake_phrases", "reply_language",
           "voice_model", "tts_model", "tts_voice", "checkpoint_steps", "user_stop", "follow_up_s", "speed",
           "custom_instructions", "theme", "ui_style", "glass_alpha", "fast_on_battery", "accent"}
    assert old <= keys
    assert {x["section"] for x in f} == {s for s, _ in webui.SECTIONS}
    ids = {b["id"] for x in f if x["kind"] == "buttons" for b in x["buttons"]}
    assert {"check_ollama", "desktop_shortcut", "clear_keys", "cal_client", "cal_connect", "cal_disconnect", "mcp_add",
            "node_check", "mcp_open", "mcp_reload", "check_updates", "classic_settings", "quit"} <= ids
    pw = [x for x in f if x["kind"] == "password"]
    assert pw and all(x["value"] == "" for x in pw)  # a saved key never goes to the page
    json.dumps(f)


def test_apply_saves_and_keeps_keys(tmp_path):
    st = C.Settings(tmp_path)
    st.set_api_key("gemini", "AIzaOld")
    ch = webui.apply(st, {"provider": "claude", "key_gemini": "", "num_ctx": "4096", "voice_on": True, "ui_style": "solid",
                          "glass_alpha": 40, "accent": "teal", "wake_phrases": "hey rovy", "autostart": True,
                          "custom_instructions": "chhota jawab", "speed": "fast"})
    assert st.api_key("gemini") == "AIzaOld"
    assert (st.provider, st.num_ctx, st.voice_on, st.ui_style, st.glass_alpha, st.accent) == ("claude", 4096, True, "solid", 40, "teal")
    assert st.custom_instructions == "chhota jawab" and st.speed == "fast"
    assert ch["look"] is True and ch["autostart"] is True
    webui.apply(st, {"key_gemini": " AIzaNew "})
    assert st.api_key("gemini") == "AIzaNew"
    assert webui.apply(st, {})["autostart"] is None


def test_js_call_is_safe():
    s = webui.js_call("rovyRecv", {"text": "a\u2028b</script><b>\"x\""})
    assert s.startswith("rovyRecv(") and "\u2028" not in s
    assert json.loads(s[len("rovyRecv("):-2]) == {"text": "a\u2028b</script><b>\"x\""}


def test_look_payload(tmp_path):
    st = C.Settings(tmp_path)
    assert webui.look(st, True, False) == {"dark": True, "glass": False, "alpha": 0.6, "accent": ["#5c7cfa", "#4dabf7"]}


def test_autostart_cmdline():
    assert autostart.cmdline(["C:/p/pythonw.exe", "C:/p/run.pyw"]) == '"C:/p/pythonw.exe" "C:/p/run.pyw" --background'


def test_page_files_present():
    web = Path(webui.__file__).resolve().parent / "web"
    html = (web / "rovy.html").read_text("utf-8")
    js = (web / "rovy.js").read_text("utf-8")
    assert 'src="rovy.js"' in html and 'href="rovy.css"' in html
    for t in ("init", "pill", "settings", "header", "history", "section", "status", "toast", "look", "focus"):
        assert f'case "{t}"' in js
    for a in ("submit", "stop", "answer", "hide", "hide_bar", "drag", "save", "action", "link", "size", "ready", "history"):
        assert f'a: "{a}"' in js
    assert 'a: "mic"' not in js and 'id="chat"' not in html  # 0.7.0: no mic button, no chat panel
    assert 'id="pin"' in html and "linkify(" in js and "function esc" in js  # answers are escaped


def test_start_menu_drops_old_name(tmp_path, monkeypatch):
    from windowsagent import shortcuts
    monkeypatch.setenv("APPDATA", str(tmp_path))
    d = shortcuts.start_menu_dir()
    d.mkdir(parents=True)
    (d / "WindowsAgent.lnk").write_text("x")

    def run(cmd, **kw):
        (d / "Friday.lnk").write_text("y")

        class R:
            returncode = 0
        return R()
    (tmp_path / "cfg").mkdir()
    st = C.Settings(tmp_path / "cfg")
    msg = shortcuts.ensure_start_menu(["py", "run.pyw"], st, run=run)
    assert "Friday" in msg and not (d / "WindowsAgent.lnk").exists() and (d / "Friday.lnk").exists()
