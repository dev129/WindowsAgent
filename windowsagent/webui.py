"""Pure logic behind Rovy's glass UI (no wx, so it is tested on Linux): the Settings form as data,
saving it back, and the messages sent to the page. The page itself is in web/rovy.html."""
from __future__ import annotations

import json

from .config import ACCENTS, DEFAULT_MODELS, EFFORTS, LANGUAGES, PROVIDERS

PROVIDER_LABELS = {"gemini": "Gemini (Google, free tier)", "claude": "Claude (Anthropic, paid)",
                   "ollama": "Ollama (is laptop pe, bina key)"}
SECTIONS = (("history", "History"), ("general", "General"), ("voice", "Voice"), ("calendar", "Google Calendar"),
            ("mcp", "MCP tools"), ("system", "System access"), ("look", "Look"), ("updates", "Updates"), ("about", "About"))
# sections where the page shows no Save button (nothing to save there)
NO_SAVE = ("history", "about")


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

    # History (0.7.0: there is no chat panel; older answers are here)
    add("history", "history", "history", "", extra.get("history") or [])
    add("history", "buttons_hist", "buttons", "", None, buttons=[{"id": "history_clear", "label": "History saaf karo", "danger": True}])

    # General
    add("general", "provider", "choice", "AI provider", st.provider, options=opts((p, PROVIDER_LABELS[p]) for p in PROVIDERS))
    add("general", "key_gemini", "password", "Gemini API key", "", hint="saved ✓ (khaali chhodo = wahi rahegi)"
        if st.api_key("gemini") else "AIza…")
    add("general", "model_gemini", "text", "Gemini model", st.model("gemini"))
    add("general", "key_claude", "password", "Claude API key", "", hint="saved ✓" if st.api_key("claude") else "sk-ant-…")
    add("general", "model_claude", "text", "Claude model", st.model("claude"))
    add("general", "model_ollama", "text", "Ollama model", st.model("ollama"))
    add("general", "ollama_url", "text", "Ollama address", st.ollama_url)
    add("general", "num_ctx", "number", "Ollama context (tokens)", st.num_ctx, min=2048, max=65536)
    add("general", "effort", "choice", "Thinking effort", st.effort, options=opts((e, e) for e in EFFORTS))
    add("general", "max_steps", "number", "Max steps per task", st.max_steps, min=5, max=150)
    add("general", "screenshots", "bool", "Screenshots bhi bhejo (zyada accurate, zyada cost)", st.screenshots)
    add("general", "autostart", "bool", "Windows ke saath start karo (seedha tray mein)", bool(extra.get("autostart")))
    add("general", "extra_hard_sites", "textarea", "Extra sites jo main khud karunga (comma se alag)", st.extra_hard_sites_text)
    add("general", "note_keys", "info", "", "Keys Windows login (DPAPI) se encrypt hoti hain aur isi laptop pe rehti hain.")
    add("general", "buttons_general", "buttons", "", None, buttons=[
        {"id": "check_ollama", "label": "Check Ollama"}, {"id": "desktop_shortcut", "label": "Desktop shortcut"},
        {"id": "clear_keys", "label": "Saved keys delete karo", "danger": True}])

    # Voice
    add("voice", "voice_engine", "seg", "Voice engine", st.voice_engine,
        options=opts((("live", "Live (speech-to-speech)"), ("classic", "Purani voice"))))
    add("voice", "live_model", "text", "Live model", st.live_model)
    add("voice", "live_barge_in", "bool", "Beech mein bol ke rok sakun (headphones lagao)", st.live_barge_in)
    add("voice", "voice_on", "bool", "Wake word sunte raho", st.voice_on,
        sub="Voice sirf wake word se chalu hoti hai, mic button nahi hai")
    add("voice", "wake_phrases", "text", "Wake words (comma se alag)", st.wake_phrases_text)
    add("voice", "voice_replies", "bool", "Jawab aur reminders bol ke sunao", st.voice_replies)
    add("voice", "reply_language", "choice", "Reply language (auto = tumhari jaisi)", st.reply_language,
        options=opts((x, x) for x in LANGUAGES))
    add("voice", "voice_model", "text", "Speech-to-text model", st.voice_model)
    add("voice", "tts_model", "text", "Voice (TTS) model", st.tts_model)
    add("voice", "tts_voice", "text", "Voice name", st.tts_voice)
    add("voice", "checkpoint_steps", "number", "Har kitne steps pe \"aage badhu?\" (0 = kabhi nahi)", st.checkpoint_steps, min=0, max=150)
    add("voice", "user_stop", "bool", "Esc do baar ya mouse hilane pe ruk jao", st.user_stop)
    add("voice", "follow_up_s", "number", "Jawab ke baad kitne second suno (0 = off)", st.follow_up_s, min=0, max=20)
    add("voice", "speed", "seg", "Speed mode", st.speed, options=opts((("default", "Default"), ("fast", "Fast (kam checks)"))))
    add("voice", "custom_instructions", "textarea", "Custom instructions (hamesha follow honge)", st.custom_instructions,
        hint="jaise: Mujhe hamesha Chrome mein kholna. Replies chhote rakhna.")

    # Calendar
    add("calendar", "cal_status", "status", "Status", extra.get("cal_status", ""))
    add("calendar", "buttons_cal", "buttons", "", None, buttons=[
        {"id": "cal_client", "label": "OAuth client file (.json) chuno…"}, {"id": "cal_connect", "label": "Connect", "primary": True},
        {"id": "cal_disconnect", "label": "Disconnect"}])
    add("calendar", "note_cal", "info", "", "Sign in tum khud browser mein karte ho; app password kabhi nahi dekhta. "
        "Sirf calendar.events permission. Har create / move / delete se pehle Allow poochta hoon.")

    # MCP
    add("mcp", "mcp_status", "status", "Servers", extra.get("mcp_status", ""))
    add("mcp", "mcp_preset", "choice", "Server add karo", (extra.get("presets") or [("", "")])[0][0],
        options=opts(extra.get("presets") or []))
    add("mcp", "buttons_mcp", "buttons", "", None, buttons=[
        {"id": "mcp_add", "label": "Add", "primary": True}, {"id": "node_check", "label": "Check Node.js"},
        {"id": "mcp_open", "label": "mcp.json kholo"}, {"id": "mcp_reload", "label": "Reload"}])
    add("mcp", "note_mcp", "info", "", "Files: sirf chuna hua folder · Memory: notes graph · Browser: apna browser "
        "(pehli baar ~150 MB). Node.js chahiye; har server ~115 MB RAM. Jo tool read-only nahi, wo har baar Allow poochega.")

    # System access
    add("system", "system_tools", "bool", "Rovy files delete aur commands chala sake", st.system_tools,
        sub="Har baar pehle tumhara Allow, phir Windows ka admin prompt")
    add("system", "note_sys", "info", "", "Bina pooche: folders padhna, files dhoondhna, apps kholna.\n"
        "Har baar poochke (Allow + Windows admin prompt): files delete (Recycle Bin mein jaati hain), PowerShell ya cmd "
        "command, install, services, registry, Windows settings. Voice se \"haan\" nahi chalega, click ya type karna hoga.\n"
        "Kabhi nahi: Windows / Program Files folders, Defender, firewall, admin prompt (UAC), boot, disk format, naya admin user.")

    # Look
    add("look", "ui_style", "style", "Style", st.ui_style,
        options=opts((("glass", "Glass"), ("solid", "Fast (solid)"))), sub="Glass ya solid")
    add("look", "theme", "seg", "Theme", st.theme, options=opts((("auto", "Auto"), ("dark", "Dark"), ("light", "Light"))),
        sub="Windows ke saath badle")
    add("look", "glass_alpha", "slider", "Glass kitna dhundhla", st.glass_alpha, min=20, max=95,
        sub="Kam = peeche ka zyada dikhega")
    add("look", "fast_on_battery", "bool", "Battery pe Fast mode (charger hatate hi solid)", st.fast_on_battery)
    add("look", "edge_glow", "bool", "Screen ke kinaron pe glow (jab Rovy kaam kare)", st.edge_glow,
        sub="Google Assistant jaisi patli line; amber matlab tumhara Allow chahiye")
    add("look", "accent", "swatches", "Accent colour", st.accent,
        options=[{"v": k, "label": k, "c1": a, "c2": b} for k, (a, b) in ACCENTS.items()], sub="Orb aur buttons ka rang")
    add("look", "note_look", "info", "", "Windows mein \"Transparency effects\" off ho toh Rovy apne aap solid rahega.")

    # Updates
    add("updates", "auto_update", "bool", "Updates apne aap install karo", st.auto_update)
    add("updates", "update_note", "status", "Last", extra.get("update_note", ""))
    add("updates", "buttons_upd", "buttons", "", None, buttons=[{"id": "check_updates", "label": "Update check karo", "primary": True}])
    add("updates", "note_upd", "info", "", "Naya version GitHub se aata hai, checksum check hota hai, aur kaam khatam hone "
        "ke baad hi lagta hai. Key aur settings same rehti hain.")

    # About
    add("about", "about", "info", "", f"Rovy {extra.get('version', '')} · Gemini brain · tumhara laptop, tumhare rules. "
        "Login, password, OTP aur payment hamesha tumhare: main rukta hoon aur screen nahi padhta.")
    add("about", "hotkeys", "info", "", "Alt+Space = type bar (Ctrl+Alt+Space bhi) · \"hi rovy\" = bolo · Ctrl+Alt+Q = roko · "
        "Esc do baar = roko · mouse top-left corner = emergency stop")
    add("about", "buttons_about", "buttons", "", None, buttons=[{"id": "classic_settings", "label": "Purani settings window"},
                                                                {"id": "use_classic", "label": "Purani plain windows use karo"},
                                                                {"id": "quit", "label": "Rovy band karo (Quit)", "danger": True}])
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
                "system_tools"):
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
    if not note or note.startswith("Abhi ") or "latest" in note.lower() or "up to date" in note.lower():
        status = "up to date ✓"
    elif note.startswith("✓ Update ho gaya"):
        status = "abhi update hua ✓"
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
