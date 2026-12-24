"""Pure logic behind Friday's glass UI (no wx, so it is tested on Linux): the Settings form as data,
saving it back, and the messages sent to the page. The page itself is in web/rovy.html."""
from __future__ import annotations

import json

from .config import ACCENTS, DEFAULT_MODELS, EFFORTS, PROVIDERS

PROVIDER_LABELS = {"gemini": "Gemini (Google, free tier)", "claude": "Claude (Anthropic, paid)",
                   "ollama": "Ollama (on this laptop, no key)"}
SECTIONS = (("history", "History"), ("general", "General"), ("apps", "Apps & speed"), ("voice", "Voice"), ("brief", "Weather & brief"),
            ("telegram", "Telegram"), ("calendar", "Google Calendar"),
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

    # Settings text is English (UK) from 0.7.0 (his ask); Friday still talks in the reply language he picks.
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
    # 0.9: NVIDIA for plain questions only (his option B)
    add("general", "plain_answers", "bool", "Answer plain questions without reading the screen", st.plain_answers,
        sub="Questions like \"When is GATE 2027?\" or \"What is RAM?\"; anything with an app, file, mail or this window still uses Gemini on the screen")
    add("general", "key_nvidia", "password", "NVIDIA API key (build.nvidia.com)", "",
        hint="saved ✓ (leave empty to keep it)" if st.api_key("nvidia") else "nvapi-…")
    add("general", "nvidia_model", "text", "NVIDIA model", st.nvidia_model)
    add("general", "note_nvidia", "info", "", "NVIDIA gets plain questions and web searches only, never your screen, mail, "
        "files or system tasks. Its free API is a trial: NVIDIA's terms say it may use what you send to improve its "
        "products, so keep personal things out. Without an NVIDIA key, Gemini (with Google Search) answers them.")
    add("general", "mask_secrets", "bool", "Hide secrets before anything goes to a cloud model", st.mask_secrets,
        sub="API keys, OTPs, passwords, card, Aadhaar, PAN and account numbers become [hidden]")
    add("general", "backup_chain", "bool", "If Gemini hits its limit, carry on with a backup model", st.backup_chain,
        sub="Desktop tasks: the backup Gemini model, then Ollama if it's installed. Never NVIDIA")
    add("general", "backup_model", "text", "Backup Gemini model (its own free quota)", st.backup_model)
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

    # Apps & speed (0.10, ideas from Freefall)
    add("apps", "act_mode", "seg", "How Friday clicks and types", st.act_mode,
        options=opts((("background", "Background"), ("drive", "Drive (real mouse)"))),
        sub="Background presses buttons and fills plain text boxes through Windows itself, so your mouse pointer "
            "stays where it is (the window Friday works in may still come to the front). If that can't work, it uses "
            "the real mouse and puts the pointer back")
    add("apps", "guide_auto", "bool", "\"Kaise karu…\" shows me the way instead of doing it", st.guide_auto,
        sub="Guide mode: Friday draws numbered arrows on the screen and explains; it never clicks. Start with \"guide:\" to force it")
    add("apps", "app_notes", "textarea", "Notes for each app (one per line, App: note)", st.app_notes,
        hint="Excel: dates are DD-MM-YYYY\nChrome: open links in a new tab\nWhatsApp: never send without asking me",
        sub="Up to 10 apps, 5 notes each. A note is sent only while Friday works in that app. No passwords here")
    add("apps", "known_topics", "textarea", "Topics I already know (Friday skips their basics)", st.known_topics,
        hint="Python\nGit\nLinux", sub="One per line, up to 40. You can also say \"I already know Docker\". No passwords here")
    add("apps", "lessons_status", "status", "Lessons Friday learnt from failed steps", extra.get("lessons") or "No lessons yet.")
    add("apps", "buttons_lessons", "buttons", "", None, buttons=[{"id": "lessons_clear", "label": "Forget the lessons", "danger": True}])
    add("apps", "replays_status", "status", "Tasks Friday remembers (done again without AI)",
        extra.get("replays") or "None yet. A task that finishes well is remembered; say \"fresh: ...\" to skip it once.")
    add("apps", "buttons_replays", "buttons", "", None, buttons=[{"id": "replays_clear", "label": "Forget remembered tasks", "danger": True}])
    add("apps", "call_limit_s", "number", "Longest wait for one AI reply (seconds)", st.call_limit_s, min=10, max=120,
        sub="After this, or at once if Gemini is busy or out of quota, Friday moves to the backup model")
    add("apps", "voice_typing", "bool", "Voice typing: Ctrl+Alt+V, speak, and it types where the cursor is", st.voice_typing,
        sub="Gemini turns your speech into text. Never in password, OTP, PIN or card boxes")
    add("apps", "meeting_brief_min", "number", "Meeting brief: minutes before each meeting (0 = off)", st.meeting_brief_min, min=0, max=60,
        sub="Title, time, place, people and agenda from Google Calendar; related mail subjects if the Google Workspace MCP is added")
    add("apps", "timing_status", "status", "Speed (last 10 AI tasks)", extra.get("timing", "") or "No AI tasks timed yet.")
    add("apps", "note_apps", "info", "", "Say \"again\", \"phir se\" or \"thoda aur\" within 30 seconds to repeat a "
        "quick command: scroll, volume, next/previous song, zoom, back, next tab.")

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
                      ("auto", "Auto (same as mine)"))), sub="The language Friday answers you in")
    # 0.9 Voice ID
    add("voice", "voiceid_on", "bool", "Voice ID: wake word works only for my voice", st.voiceid_on,
        sub="Needs Set up first. \"hi rovy stop\", typing and the bar are never blocked")
    add("voice", "voiceid_strict", "seg", "Voice ID strictness", st.voiceid_strict,
        options=opts((("normal", "Normal"), ("strict", "Strict"))))
    add("voice", "vid_status", "status", "Voice ID", extra.get("vid_status", ""))
    add("voice", "buttons_vid", "buttons", "", None, buttons=[
        {"id": "vid_setup", "label": "Set up / record again", "primary": True},
        {"id": "vid_remove", "label": "Delete my voice print", "danger": True}])
    add("voice", "note_vid", "info", "", "Set up downloads about 56 MB once (numpy, onnxruntime and the WeSpeaker model, "
        "CC-BY-4.0), each file checked against a fixed checksum. Then you say three short lines. Your voice print "
        "stays on this laptop, encrypted with your Windows login; no audio leaves the laptop for this.")
    add("voice", "voice_model", "text", "Speech-to-text model", st.voice_model)
    add("voice", "tts_model", "text", "Voice (TTS) model", st.tts_model)
    add("voice", "tts_voice", "text", "Voice name", st.tts_voice)
    add("voice", "checkpoint_steps", "number", "Ask \"carry on?\" every N steps (0 = never)", st.checkpoint_steps, min=0, max=150)
    add("voice", "user_stop", "bool", "Stop when I press Esc twice or move the mouse", st.user_stop)
    add("voice", "follow_up_s", "number", "Keep listening after a reply (seconds, 0 = off)", st.follow_up_s, min=0, max=20)
    add("voice", "speed", "seg", "Speed mode", st.speed, options=opts((("default", "Default"), ("fast", "Fast (fewer checks)"))))
    add("voice", "custom_instructions", "textarea", "Custom instructions (always followed)", st.custom_instructions,
        hint="e.g. Always open things in Chrome. Keep replies short.")

    # Weather & morning brief (0.9)
    add("brief", "user_name", "text", "What Friday calls you", st.user_name, hint="e.g. Devansh")
    add("brief", "weather_city", "text", "City for the weather", st.weather_city)
    add("brief", "brief_time", "text", "Morning brief at (HH:MM, empty = off)", st.brief_time, hint="08:30")
    add("brief", "brief_speak", "bool", "Read the brief aloud", st.brief_speak)
    add("brief", "buttons_brief", "buttons", "", None, buttons=[
        {"id": "weather_now", "label": "Weather now"}, {"id": "brief_now", "label": "Brief now", "primary": True}])
    add("brief", "note_brief", "info", "", "The brief: date, weather, today's Google Calendar and today's reminders, "
        "once a day at your time (or when Friday starts later that morning). Weather comes from Open-Meteo, which "
        "gets only the city's location; no key. Say \"weather\" or \"good morning Friday\" any time.")

    # Telegram (0.9)
    add("telegram", "telegram_on", "bool", "Take tasks from my Telegram bot", st.telegram_on)
    add("telegram", "key_telegram", "password", "Bot token (from @BotFather)", "",
        hint="saved ✓ (leave empty to keep it)" if st.api_key("telegram") else "123456789:AA…")
    add("telegram", "tg_status", "status", "Status", extra.get("tg_status", ""))
    add("telegram", "buttons_tg", "buttons", "", None, buttons=[
        {"id": "tg_pair", "label": "Pair my chat", "primary": True}, {"id": "tg_forget", "label": "Forget my chat"}])
    add("telegram", "note_tg", "info", "", "1. In Telegram, open @BotFather, send /newbot and copy the token.\n"
        "2. Paste it here, turn this on, Save, then press Pair and send the code to your bot.\n"
        "Only that one chat is listened to; anyone else gets no answer. Text and voice notes work. Deleting files, "
        "commands and system changes still need Allow and Windows' prompt on the laptop. Messages pass through "
        "Telegram's servers.")

    # Calendar
    add("calendar", "cal_status", "status", "Status", extra.get("cal_status", ""))
    add("calendar", "buttons_cal", "buttons", "", None, buttons=[
        {"id": "cal_client", "label": "Choose OAuth client file (.json)…"}, {"id": "cal_connect", "label": "Connect", "primary": True},
        {"id": "cal_disconnect", "label": "Disconnect"}])
    add("calendar", "note_cal", "info", "", "You sign in yourself in the browser; Friday never sees your password. "
        "Only the calendar.events permission. Friday asks you to Allow every create, move or delete.")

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

    if extra.get("mcp_findings"):
        add("mcp", "mcp_check", "status", "Safety check of MCP tools", "\n".join(extra["mcp_findings"]))

    # Phone (1.0)
    add("system", "phonebox_on", "bool", "Answer Allow cards from my phone too (PhoneBox)", st.phonebox_on,
        sub="Needs PhoneBox on this laptop with \"Ask on the phone\" and MCP questions on, and the phone paired. Admin steps "
            "(delete, commands) still need a click here and Windows' prompt")
    add("system", "phonebox_url", "text", "PhoneBox address", st.phonebox_url)
    add("system", "phone_status", "status", "Phone", "")
    add("system", "buttons_phone", "buttons", "", None, buttons=[{"id": "phone_test", "label": "Send a test card to my phone"}])

    # System access
    add("system", "system_tools", "bool", "Let Friday delete files and run commands", st.system_tools,
        sub="Every time: your Allow first, then Windows' admin prompt")
    add("system", "screen_read", "bool", "Screen access: Friday may read the window you're working in", st.screen_read,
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
    add("look", "edge_glow", "bool", "Glow round the screen edges while Friday works", st.edge_glow,
        sub="A thin line like Google Assistant's; amber means Friday needs your Allow")
    add("look", "accent", "swatches", "Accent colour", st.accent,
        options=[{"v": k, "label": k, "c1": a, "c2": b} for k, (a, b) in ACCENTS.items()], sub="Colour of the orb and buttons")
    add("look", "home_view", "bool", "Open the calm blue Home from the tray", st.home_view,
        sub="Transcript, Friday's orb and your laptop's health in one window; off = Settings opens instead")
    add("look", "mini_orb", "bool", "Small orb in the corner while Friday works", st.mini_orb)
    add("look", "ai_cursor", "bool", "Show a blue ring where Friday clicks or types", st.ai_cursor)
    add("look", "safe_drawing", "bool", "Safe drawing (use this if Friday's window turns black)", st.safe_drawing,
        sub="No graphics-card effects, solid look; takes effect when Friday restarts")
    add("look", "note_look", "info", "", "If Windows' \"Transparency effects\" are off, Friday stays solid by itself.")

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
    add("about", "about", "info", "", f"Friday {extra.get('version', '')} · Gemini brain · your laptop, your rules. "
        "Logins, passwords, OTPs and payments are always yours: Friday stops and doesn't read the screen.")
    add("about", "hotkeys", "info", "", "Alt+Space = type bar (Ctrl+Alt+Space too) · \"Friday\" = talk · Ctrl+Alt+Q = stop · "
        "Esc twice = stop · mouse to the top-left corner = emergency stop")
    add("about", "buttons_about", "buttons", "", None, buttons=[{"id": "welcome_again", "label": "Run first-start setup again"},
                                                                {"id": "classic_settings", "label": "Old settings window"},
                                                                {"id": "use_classic", "label": "Use the old plain windows"},
                                                                {"id": "quit", "label": "Quit Friday", "danger": True}])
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
    for prov in ("gemini", "claude", "nvidia", "telegram"):
        k = str(v.get(f"key_{prov}") or "").strip()
        if k:
            st.set_api_key(prov, k)
    for prov in ("gemini", "claude", "ollama"):
        if f"model_{prov}" in v:
            st.set_model(prov, str(v[f"model_{prov}"] or DEFAULT_MODELS[prov]))
    simple = {"ollama_url": str, "effort": str, "extra_hard_sites": None, "wake_phrases": None, "reply_language": str,
              "voice_model": str, "tts_model": str, "tts_voice": str, "voice_engine": str, "live_model": str, "speed": str,
              "custom_instructions": str, "nvidia_model": str, "backup_model": str, "weather_city": str,
              "user_name": str, "voiceid_strict": str, "act_mode": str, "app_notes": None,
              "known_topics": None, "phonebox_url": str}
    attr = {"extra_hard_sites": "extra_hard_sites_text", "wake_phrases": "wake_phrases_text"}
    for key in simple:
        if key in v:
            setattr(st, attr.get(key, key), str(v[key] if v[key] is not None else ""))
    for key, default in (("num_ctx", st.num_ctx), ("max_steps", st.max_steps), ("checkpoint_steps", st.checkpoint_steps),
                         ("follow_up_s", st.follow_up_s), ("meeting_brief_min", st.meeting_brief_min),
                         ("call_limit_s", st.call_limit_s)):
        if key in v:
            setattr(st, key, _int(v[key], default))
    for key in ("screenshots", "always_on_top", "auto_update", "voice_on", "voice_replies", "user_stop", "live_barge_in",
                "system_tools", "screen_read", "safe_drawing", "plain_answers", "mask_secrets", "backup_chain",
                "brief_speak", "telegram_on", "voiceid_on", "home_view", "mini_orb", "ai_cursor", "guide_auto",
                "voice_typing", "phonebox_on"):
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
    if "brief_time" in v:
        from .weather import valid_time
        st.brief_time = valid_time(str(v["brief_time"] or ""))
    if "autostart" in v:
        changed["autostart"] = bool(v["autostart"])
    return changed


def header(version: str, update_note: str) -> dict:
    """Top of the Settings window: "Friday" and "v0.7.0 · up to date ✓" (or the update note)."""
    note = (update_note or "").strip()
    if not note or note.startswith(("Abhi ", "Now ")) or "latest" in note.lower() or "up to date" in note.lower():
        status = "up to date ✓"
    elif note.startswith("✓ Update ho gaya") or note.startswith("✓ Updated"):
        status = "just updated ✓"
    else:
        status = note[:40]
    return {"name": "Friday", "version": f"v{version}", "status": status}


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
