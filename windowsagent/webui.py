"""Pure logic behind Rovy's glass UI (no wx, so it is tested on Linux): the Settings form as data,
saving it back, and the messages sent to the page. The page itself is in web/rovy.html."""
from __future__ import annotations

import json

from .config import ACCENTS, DEFAULT_MODELS, EFFORTS, PROVIDERS

PROVIDER_LABELS = {"gemini": "Gemini (Google, free tier)", "claude": "Claude (Anthropic, paid)",
                   "ollama": "Ollama (on this laptop, no key)"}
SECTIONS = (("history", "History"), ("general", "General"), ("voice", "Voice"), ("calendar", "Google Calendar"),
            ("mcp", "MCP tools"), ("system", "System access"), ("look", "Look"), ("updates", "Updates"), ("diagnostics", "Diagnostics"), ("about", "About"))
# sections where the page shows no Save button (nothing to save there)
NO_SAVE = ("history", "diagnostics", "about")


def js_call(fn: str, payload) -> str:
    """A safe `fn(<json>)` call for RunScript: JSON is JS, except two line-separator characters, and
    "</" can't end a script block this way because RunScript doesn't use one."""
    s = json.dumps(payload, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return f"{fn}({s});"


def opts(pairs) -> list[dict]:
    return [{"v": v, "label": label} for v, label in pairs]


def schema(st, extra: dict) -> list[dict]:
    """Every field of the old Settings dialog, plus Look (0.6.0). `extra` has values that don't live in
    Settings: autostart, cal_status, mcp_status, version, update_note, presets."""
    f = []

    def add(sec, key, kind, label, value=None, **kw):
        f.append({"section": sec, "key": key, "kind": kind, "label": label, "value": value, **kw})

    # Settings text is English (UK) from 0.7.0 (his ask); Rovy still talks in the reply language he picks.
    # History (0.7.0: there is no chat panel; older answers are here)
    add("history", "history", "history", "", extra.get("history") or [])
    add("history", "buttons_hist", "buttons", "", None, buttons=[{"id": "history_clear", "label": "Clear history", "danger": True}])

    # General
    add("general", "provider", "choice", "AI provider", st.provider, options=opts((p, PROVIDER_LABELS[p]) for p in PROVIDERS))
    add("general", "key_gemini", "password", "Gemini API key", "", hint="saved ✓ (leave empty to keep it)"
        if st.api_key("gemini") else "AIza…")
    add("general", "model_gemini", "text", "Gemini model", st.model("gemini"))
    add("general", "key_claude", "password", "Claude API key", "", hint="saved ✓" if st.api_key("claude") else "sk-ant-…")
    add("general", "model_claude", "text", "Claude model", st.model("claude"))
    add("general", "model_ollama", "text", "Ollama model", st.model("ollama"))
    add("general", "ollama_url", "text", "Ollama address", st.ollama_url)
    add("general", "num_ctx", "number", "Ollama context (tokens)", st.num_ctx, min=2048, max=65536)
    add("general", "effort", "choice", "Thinking effort", st.effort, options=opts((e, e) for e in EFFORTS))
    add("general", "max_steps", "number", "Max steps per task", st.max_steps, min=5, max=150)
    add("general", "screenshots", "bool", "Send screenshots too (more accurate, costs more)", st.screenshots)
    add("general", "autostart", "bool", "Start with Windows (straight to the tray)", bool(extra.get("autostart")))
    add("general", "extra_hard_sites", "textarea", "Extra sites you always handle yourself (comma-separated)",
        st.extra_hard_sites_text)
    add("general", "note_keys", "info", "", "Keys are encrypted with your Windows login (DPAPI) and stay on this laptop.")
    add("general", "buttons_general", "buttons", "", None, buttons=[
        {"id": "check_ollama", "label": "Check Ollama"}, {"id": "desktop_shortcut", "label": "Desktop shortcut"},
        {"id": "clear_keys", "label": "Delete saved keys", "danger": True}])

    # Voice
    add("voice", "voice_engine", "seg", "Voice engine", st.voice_engine,
        options=opts((("live", "Live (speech-to-speech)"), ("classic", "Classic voice"))))
    add("voice", "live_model", "text", "Live model", st.live_model)
    add("voice", "live_barge_in", "bool", "Let me interrupt by talking (use headphones)", st.live_barge_in)
    add("voice", "voice_on", "bool", "Listen for the wake word", st.voice_on,
        sub="Voice starts only from the wake word; there is no mic button")
    add("voice", "wake_phrases", "text", "Wake words (comma-separated)", st.wake_phrases_text)
    add("voice", "voice_replies", "bool", "Speak replies and reminders aloud", st.voice_replies)
    add("voice", "reply_language", "choice", "Reply language", st.reply_language,
        options=opts((("hinglish", "Hinglish"), ("english", "English"), ("hindi", "Hindi"),
                      ("auto", "Auto (same as mine)"))), sub="The language Rovy answers you in")
    add("voice", "voice_model", "text", "Speech-to-text model", st.voice_model)
    add("voice", "tts_model", "text", "Voice (TTS) model", st.tts_model)
    add("voice", "tts_voice", "text", "Voice name", st.tts_voice)
    add("voice", "checkpoint_steps", "number", "Ask \"carry on?\" every N steps (0 = never)", st.checkpoint_steps, min=0, max=150)
    add("voice", "user_stop", "bool", "Stop when I press Esc twice or move the mouse", st.user_stop)
    add("voice", "follow_up_s", "number", "Keep listening after a reply (seconds, 0 = off)", st.follow_up_s, min=0, max=20)
    add("voice", "speed", "seg", "Speed mode", st.speed, options=opts((("default", "Default"), ("fast", "Fast (fewer checks)"))))
    add("voice", "custom_instructions", "textarea", "Custom instructions (always followed)", st.custom_instructions,
        hint="e.g. Always open things in Chrome. Keep replies short.")

    # Calendar
    add("calendar", "cal_status", "status", "Status", extra.get("cal_status", ""))
    add("calendar", "buttons_cal", "buttons", "", None, buttons=[
        {"id": "cal_client", "label": "Choose OAuth client file (.json)…"}, {"id": "cal_connect", "label": "Connect", "primary": True},
        {"id": "cal_disconnect", "label": "Disconnect"}])
    add("calendar", "note_cal", "info", "", "You sign in yourself in the browser; Rovy never sees your password. "
        "Only the calendar.events permission. Rovy asks you to Allow every create, move or delete.")

    # MCP
    add("mcp", "mcp_status", "status", "Servers", extra.get("mcp_status", ""))
    add("mcp", "mcp_preset", "choice", "Add a server", (extra.get("presets") or [("", "")])[0][0],
        options=opts(extra.get("presets") or []))
    add("mcp", "buttons_mcp", "buttons", "", None, buttons=[
        {"id": "mcp_add", "label": "Add", "primary": True}, {"id": "node_check", "label": "Check Node.js"},
        {"id": "mcp_open", "label": "Open mcp.json"}, {"id": "mcp_reload", "label": "Reload"}])
    add("mcp", "note_mcp", "info", "", "Files: only the folder you choose · Memory: a notes graph · Browser: its own browser "
        "(about 150 MB the first time). Needs Node.js; each server uses about 115 MB of RAM. Any tool that isn't "
        "read-only asks you to Allow every call.")

    # System access
    add("system", "system_tools", "bool", "Let Rovy delete files and run commands", st.system_tools,
        sub="Every time: your Allow first, then Windows' admin prompt")
    add("system", "screen_read", "bool", "Screen access: Rovy may read the window you're working in", st.screen_read,
        sub="Needed for tasks inside apps. Password, payment and bank screens are never read")
    add("system", "note_sys", "info", "", "Without asking: reading folders, finding files, opening apps.\n"
        "Asks every time (Allow, then Windows' admin prompt): deleting files (they go to the Recycle Bin), PowerShell or "
        "cmd commands, installs, services, the registry, Windows settings. A spoken \"yes\" doesn't count; click or type.\n"
        "Never: the Windows and Program Files folders, Defender, the firewall, the admin prompt (UAC), boot settings, "
        "formatting a disk, new admin users.")

    # Look
    add("look", "ui_style", "style", "Style", st.ui_style,
        options=opts((("glass", "Glass"), ("solid", "Fast (solid)"))), sub="Glass or solid")
    add("look", "theme", "seg", "Theme", st.theme, options=opts((("auto", "Auto"), ("dark", "Dark"), ("light", "Light"))),
        sub="Auto follows Windows")
    add("look", "glass_alpha", "slider", "Glass opacity", st.glass_alpha, min=20, max=95,
        sub="Lower = more of the background shows through")
    add("look", "fast_on_battery", "bool", "Fast mode on battery (solid as soon as you unplug)", st.fast_on_battery)
    add("look", "edge_glow", "bool", "Glow round the screen edges while Rovy works", st.edge_glow,
        sub="A thin line like Google Assistant's; amber means Rovy needs your Allow")
    add("look", "accent", "swatches", "Accent colour", st.accent,
        options=[{"v": k, "label": k, "c1": a, "c2": b} for k, (a, b) in ACCENTS.items()], sub="Colour of the orb and buttons")
    add("look", "safe_drawing", "bool", "Safe drawing (use this if Rovy's window turns black)", st.safe_drawing,
        sub="No graphics-card effects, solid look; takes effect when Rovy restarts")
    add("look", "note_look", "info", "", "If Windows' \"Transparency effects\" are off, Rovy stays solid by itself.")

    # Updates
    add("updates", "auto_update", "bool", "Install updates automatically", st.auto_update)
    add("updates", "update_note", "status", "Last", extra.get("update_note", ""))
    add("updates", "buttons_upd", "buttons", "", None, buttons=[{"id": "check_updates", "label": "Check for updates", "primary": True}])
    add("updates", "note_upd", "info", "", "New versions come from GitHub, the checksum is verified, and an update is only "
        "applied once a task has finished. Your key and settings stay the same.")

    # Diagnostics (0.7.2): a check-up in plain words he can copy and send
    add("diagnostics", "note_diag", "info", "", "Checks the Gemini key and model, internet, Google Calendar, MCP tools, "
        "the microphone and wake word, and why the last task stopped. Keys and passwords never appear in the report.")
    add("diagnostics", "buttons_diag", "buttons", "", None, buttons=[
        {"id": "diag_run", "label": "Run check-up", "primary": True}, {"id": "diag_copy", "label": "Copy report"},
        {"id": "diag_folder", "label": "Open logs folder"}])
    add("diagnostics", "diag_report", "report", "", extra.get("diag_report") or "Press Run check-up.")

    # About
    add("about", "about", "info", "", f"Rovy {extra.get('version', '')} · Gemini brain · your laptop, your rules. "
        "Logins, passwords, OTPs and payments are always yours: Rovy stops and doesn't read the screen.")
    add("about", "hotkeys", "info", "", "Alt+Space = type bar (Ctrl+Alt+Space too) · \"Hi Rovy\" = talk · Ctrl+Alt+Q = stop · "
        "Esc twice = stop · mouse to the top-left corner = emergency stop")
    add("about", "buttons_about", "buttons", "", None, buttons=[{"id": "welcome_again", "label": "Run first-start setup again"},
                                                                {"id": "classic_settings", "label": "Old settings window"},
                                                                {"id": "use_classic", "label": "Use the old plain windows"},
                                                                {"id": "quit", "label": "Quit Rovy", "danger": True}])
    return f


def _int(v, default):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def apply(st, values: dict) -> dict:
    """Saves the form. Returns what changed that the app must act on. Keys: only when typed."""
    v = values or {}
    changed = {"look": False, "voice": True, "autostart": None, "on_top": True}
    if v.get("provider") in PROVIDERS:
        st.provider = v["provider"]
    for prov in ("gemini", "claude"):
        k = str(v.get(f"key_{prov}") or "").strip()
        if k:
            st.set_api_key(prov, k)
    for prov in ("gemini", "claude", "ollama"):
        if f"model_{prov}" in v:
            st.set_model(prov, str(v[f"model_{prov}"] or DEFAULT_MODELS[prov]))
    simple = {"ollama_url": str, "effort": str, "extra_hard_sites": None, "wake_phrases": None, "reply_language": str,
              "voice_model": str, "tts_model": str, "tts_voice": str, "voice_engine": str, "live_model": str, "speed": str,
              "custom_instructions": str}
    attr = {"extra_hard_sites": "extra_hard_sites_text", "wake_phrases": "wake_phrases_text"}
    for key in simple:
        if key in v:
            setattr(st, attr.get(key, key), str(v[key] if v[key] is not None else ""))
    for key, default in (("num_ctx", st.num_ctx), ("max_steps", st.max_steps), ("checkpoint_steps", st.checkpoint_steps),
                         ("follow_up_s", st.follow_up_s)):
        if key in v:
            setattr(st, key, _int(v[key], default))
    for key in ("screenshots", "always_on_top", "auto_update", "voice_on", "voice_replies", "user_stop", "live_barge_in",
                "system_tools", "screen_read", "safe_drawing"):
        if key in v:
            setattr(st, key, bool(v[key]))
    before = (st.ui_style, st.theme, st.glass_alpha, st.accent, st.fast_on_battery, st.edge_glow)
    for key in ("ui_style", "theme", "accent"):
        if key in v:
            setattr(st, key, str(v[key]))
    if "glass_alpha" in v:
        st.glass_alpha = _int(v["glass_alpha"], st.glass_alpha)
    for key in ("fast_on_battery", "edge_glow"):
        if key in v:
            setattr(st, key, bool(v[key]))
    changed["look"] = before != (st.ui_style, st.theme, st.glass_alpha, st.accent, st.fast_on_battery, st.edge_glow)
    if "autostart" in v:
        changed["autostart"] = bool(v["autostart"])
    return changed


def header(version: str, update_note: str) -> dict:
    """Top of the Settings window: "Rovy" and "v0.7.0 · up to date ✓" (or the update note)."""
    note = (update_note or "").strip()
    if not note or note.startswith(("Abhi ", "Now ")) or "latest" in note.lower() or "up to date" in note.lower():
        status = "up to date ✓"
    elif note.startswith("✓ Update ho gaya") or note.startswith("✓ Updated"):
        status = "just updated ✓"
    else:
        status = note[:40]
    return {"name": "Rovy", "version": f"v{version}", "status": status}


def look(st, dark: bool, glass: bool) -> dict:
    a, b = ACCENTS[st.accent]
    return {"dark": dark, "glass": glass, "alpha": st.glass_alpha / 100.0, "accent": [a, b]}


PILL_MODES = ("listening", "thinking", "speaking", "working", "waiting", "done", "error")


def pill_mode(voice_state: str) -> str:
    """ui_theme.voice_state() names -> pill modes."""
    return {"listening": "listening", "thinking": "thinking", "speaking": "speaking", "working": "working",
            "waiting": "waiting", "error": "error"}.get(voice_state, "done")


def end_text(summary: str, ok: bool, reason: str = "") -> str:
    """What the bar and History say when a task ends. 0.7.2: never a bare "Ruk gaya" that hides why."""
    if summary:
        return summary
    if ok:
        return "Ho gaya."
    reason = (reason or "").strip()
    if not reason:
        return "Ruk gaya. Wajah pata nahi chali: tray > Diagnose (ya likho \"kya dikkat hai\")."
    return "Ruk gaya: " + reason
