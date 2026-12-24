"""Settings in %APPDATA%\\Friday (moved from %APPDATA%\\WindowsAgent in 0.6.0). API keys are encrypted with Windows DPAPI (your login)."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
import threading
from pathlib import Path

DEFAULT_MODELS = {"claude": "claude-opus-5-5", "gemini": "gemini-helium", "ollama": "qwen3.5:4b"}
PROVIDERS = ("gemini", "claude", "ollama")
PROVIDER_NAMES = {"gemini": "Gemini", "claude": "Claude", "ollama": "Ollama (local)"}
NEEDS_KEY = {"gemini": True, "claude": True, "ollama": False}
EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")  # 1.0.1: minimal first, the fastest
LANGUAGES = ("hinglish", "english", "hindi", "auto")
SPEEDS = ("default", "fast")
VOICE_ENGINES = ("live", "classic")
THEMES = ("auto", "light", "dark")


NVIDIA_URL = "https://integrate.api.nvidia.com/v1"
NVIDIA_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"

UI_STYLES = ("glass", "solid")
ACCENTS = {"indigo": ("#5c7cfa", "#4dabf7"), "teal": ("#12b886", "#3bc9db"), "pink": ("#e64980", "#f783ac"),
           "orange": ("#f76707", "#ffa94d"), "gray": ("#868e96", "#adb5bd")}
OLD_WAKE = "hey jarvis, ok jarvis"
V6_WAKE = "hey rovy, ok rovy"
R7_WAKE = "hi rovy, hey rovy, ok rovy"  # 0.7.0: he says "hi rovy"
NEW_WAKE = "friday"  # 0.12: the app is Friday; he said just "friday"


def app_dir() -> Path:
    """%APPDATA%\\Friday. The first time, everything in the old %APPDATA%\\WindowsAgent folder (keys, settings,
    memory, reminders, Calendar sign-in, skills, mcp.json) is copied over; the old folder stays as a backup.
    If the copy fails, the old folder keeps being used so nothing is lost."""
    base = Path(os.environ.get("APPDATA") or str(Path.home() / ".config"))
    new = base / "Friday"
    # 0.12 rename: Rovy's folder first; very old installs still have the WindowsAgent one (0.6.0 rename)
    old = next((d for d in (base / "Rovy", base / "WindowsAgent") if d.is_dir()), None)
    if not new.exists() and old is not None:
        import shutil
        tmp = base / "Friday.moving"
        try:
            if tmp.exists():
                shutil.rmtree(tmp)
            shutil.copytree(old, tmp)
            (tmp / f"migrated_from_{old.name.lower()}.txt").write_text(
                f"Copied from %APPDATA%\\{old.name} by Friday\n", "utf-8")
            tmp.rename(new)
        except OSError:
            return old
    new.mkdir(parents=True, exist_ok=True)
    return new


# ---------------------------------------------------------------- DPAPI (Windows) with a test fallback

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    from ctypes import wintypes  # noqa: F401  (Windows only)

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    inp = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    entropy_raw = b"WindowsAgent-v1"
    ebuf = ctypes.create_string_buffer(entropy_raw, len(entropy_raw))
    ent = _Blob(len(entropy_raw), ctypes.cast(ebuf, ctypes.POINTER(ctypes.c_char)))
    CRYPTPROTECT_UI_FORBIDDEN = 0x1
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out))
    if not ok:
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def protect(s: str) -> str:
    if sys.platform != "win32":  # tests on Linux only; never used for real keys there
        return "plain:" + base64.b64encode(s.encode()).decode()
    return "dpapi:" + base64.b64encode(_dpapi(s.encode("utf-8"), True)).decode()


def unprotect(s: str) -> str | None:
    try:
        kind, b64 = s.split(":", 1)
        raw = base64.b64decode(b64)
        if kind == "dpapi":
            return _dpapi(raw, False).decode("utf-8")
        if kind == "plain" and sys.platform != "win32":
            return raw.decode()
    except Exception:
        return None
    return None


# ---------------------------------------------------------------- Settings

class Settings:
    def __init__(self, folder: Path | None = None):
        self.folder = folder or app_dir()
        self._file = self.folder / "settings.json"
        self._keys_file = self.folder / "keys.json"
        self._lock = threading.Lock()
        self._d = self._load(self._file)
        self._keys = self._load(self._keys_file)
        self.migrate()

    @staticmethod
    def _load(p: Path) -> dict:
        try:
            return json.loads(p.read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        with self._lock:
            self._file.write_text(json.dumps(self._d, indent=2), "utf-8")

    # provider
    @property
    def provider(self) -> str:
        p = self._d.get("provider", "gemini")
        return p if p in PROVIDERS else "gemini"

    @provider.setter
    def provider(self, v: str) -> None:
        self._d["provider"] = v if v in PROVIDERS else "gemini"
        self._save()

    @property
    def provider_name(self) -> str:
        return PROVIDER_NAMES[self.provider]

    # keys
    def api_key(self, provider: str) -> str | None:
        enc = self._keys.get(provider)
        return unprotect(enc) if enc else None

    def set_api_key(self, provider: str, key: str | None) -> None:
        key = (key or "").strip()
        with self._lock:
            if key:
                self._keys[provider] = protect(key)
            else:
                self._keys.pop(provider, None)
            self._keys_file.write_text(json.dumps(self._keys), "utf-8")

    # model
    def model(self, provider: str) -> str:
        return (self._d.get(f"model_{provider}") or DEFAULT_MODELS[provider]).strip()

    def set_model(self, provider: str, v: str) -> None:
        self._d[f"model_{provider}"] = v.strip() or DEFAULT_MODELS[provider]
        self._save()

    def _get(self, k, default):
        return self._d.get(k, default)

    def _set(self, k, v):
        self._d[k] = v
        self._save()

    effort = property(lambda s: s._get("effort", "minimal") if s._get("effort", "minimal") in EFFORTS else "minimal",
                      lambda s, v: s._set("effort", v if v in EFFORTS else "minimal"))
    # 1.0.1: one model call never runs longer than this; then Friday moves to the backup model
    call_limit_s = property(lambda s: max(10, min(120, int(s._get("call_limit_s", 25) or 25))),
                            lambda s, v: s._set("call_limit_s", max(10, min(120, int(v or 25)))))
    screenshots = property(lambda s: bool(s._get("screenshots", False)), lambda s, v: s._set("screenshots", bool(v)))
    max_steps = property(lambda s: max(5, min(150, int(s._get("max_steps", 40)))),
                         lambda s, v: s._set("max_steps", max(5, min(150, int(v)))))
    always_on_top = property(lambda s: bool(s._get("always_on_top", True)), lambda s, v: s._set("always_on_top", bool(v)))
    extra_hard_sites_text = property(lambda s: str(s._get("extra_hard_sites", "")),
                                     lambda s, v: s._set("extra_hard_sites", str(v).strip()))
    ollama_url = property(lambda s: str(s._get("ollama_url", "http://127.0.0.1:11434")) or "http://127.0.0.1:11434",
                          lambda s, v: s._set("ollama_url", str(v).strip() or "http://127.0.0.1:11434"))
    num_ctx = property(lambda s: max(2048, min(65536, int(s._get("num_ctx", 8192)))),
                       lambda s, v: s._set("num_ctx", max(2048, min(65536, int(v)))))
    auto_update = property(lambda s: bool(s._get("auto_update", True)), lambda s, v: s._set("auto_update", bool(v)))
    update_url = property(lambda s: str(s._get("update_url", DEFAULT_UPDATE_URL)),
                          lambda s, v: s._set("update_url", str(v).strip()))
    update_urls = property(lambda s: [s._d["update_url"]] if s._d.get("update_url") else list(DEFAULT_UPDATE_URLS))
    voice_engine = property(lambda s: s._get("voice_engine", "live") if s._get("voice_engine", "live") in VOICE_ENGINES else "live",
                            lambda s, v: s._set("voice_engine", v if v in VOICE_ENGINES else "live"))
    live_model = property(lambda s: str(s._get("live_model", "gemini-4-live")).strip() or "gemini-4-live",
                          lambda s, v: s._set("live_model", str(v).strip() or "gemini-4-live"))
    live_barge_in = property(lambda s: bool(s._get("live_barge_in", False)), lambda s, v: s._set("live_barge_in", bool(v)))
    theme = property(lambda s: s._get("theme", "auto") if s._get("theme", "auto") in THEMES else "auto",
                     lambda s, v: s._set("theme", v if v in THEMES else "auto"))

    # look + tray (0.6.0, Friday)
    ui_style = property(lambda s: s._get("ui_style", "glass") if s._get("ui_style", "glass") in UI_STYLES else "glass",
                        lambda s, v: s._set("ui_style", v if v in UI_STYLES else "glass"))
    glass_alpha = property(lambda s: max(20, min(95, int(s._get("glass_alpha", 60)))),
                           lambda s, v: s._set("glass_alpha", max(20, min(95, int(v)))))
    fast_on_battery = property(lambda s: bool(s._get("fast_on_battery", True)),
                               lambda s, v: s._set("fast_on_battery", bool(v)))
    accent = property(lambda s: s._get("accent", "indigo") if s._get("accent", "indigo") in ACCENTS else "indigo",
                      lambda s, v: s._set("accent", v if v in ACCENTS else "indigo"))
    safe_drawing = property(lambda s: bool(s._get("safe_drawing", False)), lambda s, v: s._set("safe_drawing", bool(v)))
    edge_glow = property(lambda s: bool(s._get("edge_glow", True)), lambda s, v: s._set("edge_glow", bool(v)))
    onboarded = property(lambda s: bool(s._get("onboarded", False)), lambda s, v: s._set("onboarded", bool(v)))
    screen_read = property(lambda s: bool(s._get("screen_read", True)), lambda s, v: s._set("screen_read", bool(v)))
    system_tools = property(lambda s: bool(s._get("system_tools", True)), lambda s, v: s._set("system_tools", bool(v)))
    tray_tips = property(lambda s: int(s._get("tray_tips", 0)), lambda s, v: s._set("tray_tips", int(v)))

    # voice / jarvis-upgrade (0.3.0)
    voice_on = property(lambda s: bool(s._get("voice_on", True)), lambda s, v: s._set("voice_on", bool(v)))
    voice_replies = property(lambda s: bool(s._get("voice_replies", True)), lambda s, v: s._set("voice_replies", bool(v)))
    wake_phrases_text = property(lambda s: str(s._get("wake_phrases", NEW_WAKE)),
                                 lambda s, v: s._set("wake_phrases", str(v).strip() or NEW_WAKE))
    voice_model = property(lambda s: str(s._get("voice_model", "gemini-helium")).strip() or "gemini-helium",
                           lambda s, v: s._set("voice_model", str(v).strip() or "gemini-helium"))
    tts_model = property(lambda s: str(s._get("tts_model", "gemini-3.8-flash-lite-tts")).strip() or "gemini-3.8-flash-lite-tts",
                         lambda s, v: s._set("tts_model", str(v).strip() or "gemini-3.8-flash-lite-tts"))
    tts_voice = property(lambda s: str(s._get("tts_voice", "Kore")).strip() or "Kore",
                         lambda s, v: s._set("tts_voice", str(v).strip() or "Kore"))
    reply_language = property(lambda s: s._get("reply_language", "hinglish") if s._get("reply_language", "hinglish") in LANGUAGES else "hinglish",
                              lambda s, v: s._set("reply_language", v if v in LANGUAGES else "hinglish"))
    checkpoint_steps = property(lambda s: max(0, min(150, int(s._get("checkpoint_steps", 15)))),
                                lambda s, v: s._set("checkpoint_steps", max(0, min(150, int(v)))))
    user_stop = property(lambda s: bool(s._get("user_stop", True)), lambda s, v: s._set("user_stop", bool(v)))
    follow_up_s = property(lambda s: max(0, min(20, int(s._get("follow_up_s", 8)))),
                           lambda s, v: s._set("follow_up_s", max(0, min(20, int(v)))))
    speed = property(lambda s: s._get("speed", "default") if s._get("speed", "default") in SPEEDS else "default",
                     lambda s, v: s._set("speed", v if v in SPEEDS else "default"))
    custom_instructions = property(lambda s: str(s._get("custom_instructions", ""))[:2000],
                                   lambda s, v: s._set("custom_instructions", str(v or "").strip()[:2000]))
    effective_effort = property(lambda s: "minimal" if s.speed == "fast" else s.effort)

    # 0.9: NVIDIA for plain questions (his option B), OpenUltron features, calm blue HUD
    plain_answers = property(lambda s: bool(s._get("plain_answers", True)), lambda s, v: s._set("plain_answers", bool(v)))
    nvidia_model = property(lambda s: str(s._get("nvidia_model", NVIDIA_MODEL)).strip() or NVIDIA_MODEL,
                            lambda s, v: s._set("nvidia_model", str(v).strip() or NVIDIA_MODEL))
    nvidia_url = property(lambda s: str(s._get("nvidia_url", NVIDIA_URL)).strip() or NVIDIA_URL,
                          lambda s, v: s._set("nvidia_url", str(v).strip() or NVIDIA_URL))
    mask_secrets = property(lambda s: bool(s._get("mask_secrets", True)), lambda s, v: s._set("mask_secrets", bool(v)))
    backup_chain = property(lambda s: bool(s._get("backup_chain", True)), lambda s, v: s._set("backup_chain", bool(v)))
    backup_model = property(lambda s: str(s._get("backup_model", "gemini-3.8-flash")).strip() or "gemini-3.8-flash",
                            lambda s, v: s._set("backup_model", str(v).strip() or "gemini-3.8-flash"))
    ai_cursor = property(lambda s: bool(s._get("ai_cursor", True)), lambda s, v: s._set("ai_cursor", bool(v)))
    # 0.10 (Freefall ideas)
    act_mode = property(lambda s: s._get("act_mode", "background") if s._get("act_mode", "background") in ("background", "drive")
                        else "background", lambda s, v: s._set("act_mode", v if v in ("background", "drive") else "background"))
    guide_auto = property(lambda s: bool(s._get("guide_auto", True)), lambda s, v: s._set("guide_auto", bool(v)))
    known_topics = property(lambda s: str(s._get("known_topics", ""))[:3000], lambda s, v: s._set("known_topics", str(v or "")[:3000]))
    phonebox_on = property(lambda s: bool(s._get("phonebox_on", False)), lambda s, v: s._set("phonebox_on", bool(v)))
    phonebox_url = property(lambda s: str(s._get("phonebox_url", "http://127.0.0.1:8765/api/codex/mcp")),
                            lambda s, v: s._set("phonebox_url", str(v or "").strip()))
    meeting_brief_min = property(lambda s: max(0, min(60, int(s._get("meeting_brief_min", 10) or 0))),
                                 lambda s, v: s._set("meeting_brief_min", max(0, min(60, int(v or 0)))))
    voice_typing = property(lambda s: bool(s._get("voice_typing", True)), lambda s, v: s._set("voice_typing", bool(v)))
    app_notes = property(lambda s: str(s._get("app_notes", ""))[:4000], lambda s, v: s._set("app_notes", str(v or "")[:4000]))
    weather_city = property(lambda s: str(s._get("weather_city", "Jaipur")).strip()[:60] or "Jaipur",
                            lambda s, v: s._set("weather_city", str(v).strip()[:60] or "Jaipur"))
    brief_time = property(lambda s: str(s._get("brief_time", "")), lambda s, v: s._set("brief_time", str(v)))
    brief_last = property(lambda s: str(s._get("brief_last", "")), lambda s, v: s._set("brief_last", str(v)))
    brief_speak = property(lambda s: bool(s._get("brief_speak", True)), lambda s, v: s._set("brief_speak", bool(v)))
    user_name = property(lambda s: str(s._get("user_name", "")).strip()[:40], lambda s, v: s._set("user_name", str(v).strip()[:40]))
    telegram_on = property(lambda s: bool(s._get("telegram_on", False)), lambda s, v: s._set("telegram_on", bool(v)))
    telegram_chat = property(lambda s: int(s._get("telegram_chat", 0) or 0), lambda s, v: s._set("telegram_chat", int(v or 0)))
    voiceid_on = property(lambda s: bool(s._get("voiceid_on", False)), lambda s, v: s._set("voiceid_on", bool(v)))
    voiceid_strict = property(lambda s: s._get("voiceid_strict", "normal") if s._get("voiceid_strict", "normal") in ("normal", "strict") else "normal",
                              lambda s, v: s._set("voiceid_strict", v if v in ("normal", "strict") else "normal"))
    home_view = property(lambda s: bool(s._get("home_view", True)), lambda s, v: s._set("home_view", bool(v)))
    mini_orb = property(lambda s: bool(s._get("mini_orb", False)), lambda s, v: s._set("mini_orb", bool(v)))

    @property
    def wake_phrases(self) -> list[str]:
        out = []
        for x in self.wake_phrases_text.replace("\n", ",").split(","):
            x = " ".join(x.lower().split())
            if x and x not in out:
                out.append(x)
        return out or ["friday"]

    def migrate(self) -> None:
        """One-time moves for older settings files (0.2.x -> 0.3.0)."""
        if not self._d:  # 0.12: a brand-new settings file starts on today's defaults ("friday")
            self._d["schema"] = 9
            return
        changed = int(self._d.get("schema", 1)) < 9
        if int(self._d.get("schema", 1)) < 3:
            if self._d.get("model_gemini") == "gemini-3.8-flash":
                self._d["model_gemini"] = "gemini-helium"
            self._d["schema"] = 3
        if int(self._d.get("schema", 1)) < 4:
            if self._d.get("update_url") in OLD_UPDATE_URLS:
                self._d.pop("update_url", None)  # repo is private: updates come from the releases repo
            self._d["schema"] = 4
        if int(self._d.get("schema", 1)) < 5:
            if self._d.get("update_url") in OLD_UPDATE_URLS:
                self._d.pop("update_url", None)  # use the default list
            self._d["schema"] = 5
        if int(self._d.get("schema", 1)) < 6:  # 0.6.0: the app is called Friday now
            if " ".join(str(self._d.get("wake_phrases", OLD_WAKE)).split()) == OLD_WAKE:
                self._d["wake_phrases"] = R7_WAKE
            self._d["schema"] = 6
        if int(self._d.get("schema", 1)) < 7:  # 0.7.0: "hi rovy" too, unless he changed the words himself
            if " ".join(str(self._d.get("wake_phrases", V6_WAKE)).split()) == V6_WAKE:
                self._d["wake_phrases"] = R7_WAKE
            self._d["schema"] = 7
        if int(self._d.get("schema", 1)) < 8:  # 0.12: Friday; "friday" wakes it, his old words still work
            words = [w.strip() for w in str(self._d.get("wake_phrases", R7_WAKE)).split(",") if w.strip()]
            low = [" ".join(w.lower().split()) for w in words]
            if "friday" not in low and any("rovy" in w for w in low):  # his own other words stay as they are
                self._d["wake_phrases"] = ", ".join(["friday"] + words)
            self._d["schema"] = 8
        if int(self._d.get("schema", 1)) < 9:  # 1.0.1: the old default "low" becomes "minimal" (faster)
            if self._d.get("effort", "low") == "low":
                self._d["effort"] = "minimal"
            self._d["schema"] = 9
        if changed:
            try:
                self._save()
            except OSError:
                pass

    @property
    def extra_hard_sites(self) -> list[str]:
        return [x.strip().lower() for x in self.extra_hard_sites_text.replace("\n", ",").split(",") if x.strip()]


# Tried in order: the public source repo's dist/ (public since 19 Dec), then the releases repo (if made public).
OLD_UPDATE_URLS = ("https://raw.githubusercontent.com/dev129/WindowsAgent/main/dist/latest.json",
                   "https://raw.githubusercontent.com/dev129/WindowsAgent-releases/main/latest.json")
# 0.12: the repo is dev129/open-friday; GitHub still serves the old name's raw links, kept as a fallback
DEFAULT_UPDATE_URLS = ("https://raw.githubusercontent.com/dev129/open-friday/main/dist/latest.json",) + OLD_UPDATE_URLS
DEFAULT_UPDATE_URL = DEFAULT_UPDATE_URLS[0]
