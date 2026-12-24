"""CI only: a real older portable app (0.5.0, 0.6.0, 0.7.2, 0.8.0, 0.9.0, 0.10.1, 0.11.0, 0.12.0, 1.0.0 or 1.0.1) updates itself to the new version, like on the laptop.
  python upgrade_check.py before APP_DIR URL   (run with the 0.5.0 portable Python)
  python upgrade_check.py after APP_DIR        (same Python, new process)
APP_DIR is the portable folder's app\\ folder. APPDATA must be a throw-away folder."""
import json
import sys
from pathlib import Path

phase, app = sys.argv[1], Path(sys.argv[2])
sys.path.insert(0, str(app))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
FAKE = "AIzaUPGRADE-TEST-not-a-real-key"

if phase == "before":
    url = sys.argv[3]
    import windowsagent
    from windowsagent import updater
    from windowsagent.config import Settings
    print("installed version:", windowsagent.VERSION)
    assert windowsagent.VERSION in ("0.5.0", "0.6.0", "0.7.2", "0.8.0", "0.9.0", "0.10.1", "0.11.0", "0.12.0", "1.0.0", "1.0.1")
    st = Settings()  # %APPDATA%\WindowsAgent (0.5.0) or %APPDATA%\Rovy (0.6.0), the way that version keeps it
    st.set_api_key("gemini", FAKE)
    st.voice_on = True
    st._set("update_url", url)
    print("old settings folder:", st.folder)
    info = updater.check_any(st.update_urls)  # the same calls AgentApp.check_updates makes in 0.5.0
    print("update found:", info and info.get("version"))
    assert info, "0.5.0 did not see the new version"
    print("needs full download:", updater.needs_full(info), "can self-update:", updater.can_self_update())
    assert not updater.needs_full(info) and updater.can_self_update()
    v = updater.apply(info)
    print("UPGRADE APPLIED", v)
else:
    import windowsagent
    from windowsagent.config import Settings, app_dir
    from windowsagent import gui_web
    d = app_dir()
    st = Settings(d)
    res = {"version": windowsagent.VERSION, "name": windowsagent.APP_NAME, "folder": str(d),
           "old_folder_kept": (d.parent / "WindowsAgent").is_dir(),
           "key_same": st.api_key("gemini") == FAKE, "wake": st.wake_phrases_text, "voice_on": st.voice_on,
           "webview2": gui_web.available(), "package_from": str(Path(windowsagent.__file__).parent)}
    print("AFTER", json.dumps(res))
    assert res["version"] not in ("0.5.0", "0.6.0", "0.7.2", "0.8.0", "0.9.0", "0.10.1", "0.11.0", "0.12.0", "1.0.0", "1.0.1") and res["name"] == "Friday"
    # 0.12: settings copied to %APPDATA%\\Friday; "friday" wakes it, the old words still work
    # a laptop that started on 0.12 (only %APPDATA%\\Friday, fresh wake words) keeps just "friday"
    started_as_friday = not (d.parent / "Rovy").is_dir() and not (d.parent / "WindowsAgent").is_dir()
    want = "friday" if started_as_friday else "friday, hi rovy, hey rovy, ok rovy"
    assert d.name == "Friday" and res["key_same"] and res["voice_on"] and res["wake"] == want, (res["wake"], want)
    assert res["webview2"]
    assert st.effort == "minimal", st.effort  # 1.0.1: the fastest thinking level after the update
    print("UPGRADE CHECK OK")
