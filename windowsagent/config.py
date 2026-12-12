"""Settings in %APPDATA%\\WindowsAgent. API keys are encrypted with Windows DPAPI (your login)."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
import threading
from pathlib import Path

DEFAULT_MODELS = {"claude": "claude-opus-5-5", "gemini": "gemini-3.8-flash", "ollama": "qwen3.5:4b"}
PROVIDERS = ("gemini", "claude", "ollama")
PROVIDER_NAMES = {"gemini": "Gemini", "claude": "Claude", "ollama": "Ollama (local)"}
NEEDS_KEY = {"gemini": True, "claude": True, "ollama": False}
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def app_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "WindowsAgent"
    d.mkdir(parents=True, exist_ok=True)
    return d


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

    @property
    def extra_hard_sites(self) -> list[str]:
        return [x.strip().lower() for x in self.extra_hard_sites_text.replace("\n", ",").split(",") if x.strip()]


DEFAULT_UPDATE_URL = "https://raw.githubusercontent.com/dev129/WindowsAgent/main/dist/latest.json"
