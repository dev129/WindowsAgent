"""Settings in %APPDATA%\\Rovy (moved from %APPDATA%\\WindowsAgent in 0.6.0). API keys are encrypted with Windows DPAPI (your login)."""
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
EFFORTS = ("low", "medium", "high", "xhigh", "max")
LANGUAGES = ("hinglish", "english", "hindi", "auto")
SPEEDS = ("default", "fast")
VOICE_ENGINES = ("live", "classic")
THEMES = ("auto", "light", "dark")


UI_STYLES = ("glass", "solid")
ACCENTS = {"indigo": ("#5c7cfa", "#4dabf7"), "teal": ("#12b886", "#3bc9db"), "pink": ("#e64980", "#f783ac"),
           "orange": ("#f76707", "#ffa94d"), "gray": ("#868e96", "#adb5bd")}
OLD_WAKE = "hey jarvis, ok jarvis"
V6_WAKE = "hey rovy, ok rovy"
NEW_WAKE = "hi rovy, hey rovy, ok rovy"  # 0.7.0: he says "hi rovy"


def app_dir() -> Path:
    """%APPDATA%\\Rovy. The first time, everything in the old %APPDATA%\\WindowsAgent folder (keys, settings,
    memory, reminders, Calendar sign-in, skills, mcp.json) is copied over; the old folder stays as a backup.
    If the copy fails, the old folder keeps being used so nothing is lost."""
    base = Path(os.environ.get("APPDATA") or str(Path.home() / ".config"))
    new, old = base / "Rovy", base / "WindowsAgent"
    if not new.exists() and old.is_dir():
        import shutil
        tmp = base / "Rovy.moving"
        try:
            if tmp.exists():
                shutil.rmtree(tmp)
            shutil.copytree(old, tmp)
            (tmp / "migrated_from_windowsagent.txt").write_text("Copied from %APPDATA%\\WindowsAgent by Rovy 0.6.0\n", "utf-8")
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

    effort = property(lambda s: s._get("effort", "low") if s._get("effort", "low") in EFFORTS else "low",
                      lambda s, v: s._set("effort", v if v in EFFORTS else "low"))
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

    # look + tray (0.6.0, Rovy)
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
    effective_effort = property(lambda s: "low" if s.speed == "fast" else s.effort)

    @property
    def wake_phrases(self) -> list[str]:
        out = []
        for x in self.wake_phrases_text.replace("\n", ",").split(","):
            x = " ".join(x.lower().split())
            if x and x not in out:
                out.append(x)
        return out or ["hi rovy"]

    def migrate(self) -> None:
        """One-time moves for older settings files (0.2.x -> 0.3.0)."""
        changed = int(self._d.get("schema", 1)) < 7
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
        if int(self._d.get("schema", 1)) < 6:  # 0.6.0: the app is called Rovy now
            if " ".join(str(self._d.get("wake_phrases", OLD_WAKE)).split()) == OLD_WAKE:
                self._d["wake_phrases"] = NEW_WAKE
            self._d["schema"] = 6
        if int(self._d.get("schema", 1)) < 7:  # 0.7.0: "hi rovy" too, unless he changed the words himself
            if " ".join(str(self._d.get("wake_phrases", V6_WAKE)).split()) == V6_WAKE:
                self._d["wake_phrases"] = NEW_WAKE
            self._d["schema"] = 7
        if changed:
            try:
                self._save()
            except OSError:
                pass

    @property
    def extra_hard_sites(self) -> list[str]:
        return [x.strip().lower() for x in self.extra_hard_sites_text.replace("\n", ",").split(",") if x.strip()]


# Tried in order: the public source repo's dist/ (public since 19 Dec), then the releases repo (if made public).
DEFAULT_UPDATE_URLS = ("https://raw.githubusercontent.com/dev129/WindowsAgent/main/dist/latest.json",
                       "https://raw.githubusercontent.com/dev129/WindowsAgent-releases/main/latest.json")
DEFAULT_UPDATE_URL = DEFAULT_UPDATE_URLS[0]
OLD_UPDATE_URLS = DEFAULT_UPDATE_URLS
