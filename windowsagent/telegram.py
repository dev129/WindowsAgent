"""Telegram-to-Friday (0.9, OpenUltron idea). He makes his own bot with @BotFather and pastes its
token in Settings (DPAPI-encrypted like the other keys). Friday long-polls that bot and takes text
and voice notes only from the one private chat he paired with a 6-digit code shown on the laptop.
Everything else is ignored without a reply. Tasks from Telegram go through the same gate: anything
that deletes, runs commands or changes the system still waits for Allow + Windows' prompt ON THE LAPTOP."""
from __future__ import annotations

import json
import random
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

API = "https://api.telegram.org"
PAIR_TTL = 600  # seconds the pairing code stays valid
MAX_VOICE_BYTES = 5_000_000


class TelegramError(Exception):
    pass


def _redact(s: str, token: str) -> str:
    return s.replace(token, "<token>") if token else s


def http_call(token: str, method: str, params: dict | None = None, timeout: float = 60.0) -> dict:
    url = f"{API}/bot{token}/{method}"
    data = json.dumps(params or {}).encode("utf-8")
    r = urllib.request.Request(url, data=data, method="POST", headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            d = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read().decode("utf-8", "replace"))
        except ValueError:
            raise TelegramError(f"Telegram HTTP {e.code}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
        raise TelegramError(_redact(f"Telegram not reachable: {e}", token)) from None
    if not d.get("ok"):
        raise TelegramError(f"Telegram: {d.get('description') or 'error'} ({d.get('error_code', '?')})")
    return d.get("result")


def http_file(token: str, path: str, timeout: float = 60.0) -> bytes:
    url = f"{API}/file/bot{token}/{urllib.parse.quote(path)}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.read(MAX_VOICE_BYTES + 1)
    except Exception as e:
        raise TelegramError(_redact(f"voice note download failed: {e}", token)) from None


@dataclass
class Incoming:
    update_id: int
    chat_id: int
    private: bool
    text: str = ""
    voice_file: str = ""  # file_id of a voice note
    voice_secs: int = 0
    sender: str = ""


def parse_update(u: dict) -> Incoming | None:
    m = u.get("message") or u.get("edited_message")
    if not isinstance(m, dict):
        return None
    chat = m.get("chat") or {}
    who = m.get("from") or {}
    inc = Incoming(int(u.get("update_id", 0)), int(chat.get("id", 0)), chat.get("type") == "private",
                   sender=who.get("first_name") or who.get("username") or "")
    if isinstance(m.get("text"), str):
        inc.text = m["text"].strip()
    v = m.get("voice") or m.get("audio")
    if isinstance(v, dict) and v.get("file_id"):
        inc.voice_file, inc.voice_secs = v["file_id"], int(v.get("duration") or 0)
    return inc if (inc.text or inc.voice_file) else None


class Pairing:
    def __init__(self, clock: Callable[[], float] = time.time, rng: random.Random | None = None):
        self.clock, self.rng = clock, rng or random.SystemRandom()
        self.code, self.until = "", 0.0

    def start(self) -> str:
        self.code = f"{self.rng.randrange(0, 1_000_000):06d}"
        self.until = self.clock() + PAIR_TTL
        return self.code

    def check(self, text: str) -> bool:
        t = (text or "").strip().removeprefix("/pair").strip().removeprefix("/start").strip()
        ok = bool(self.code) and self.clock() < self.until and t == self.code
        if ok:
            self.code, self.until = "", 0.0
        return ok

    @property
    def active(self) -> bool:
        return bool(self.code) and self.clock() < self.until


def chunks(text: str, n: int = 3900) -> list[str]:
    text = text or "…"
    return [text[i:i + n] for i in range(0, len(text), n)][:5]


HELP = ("Main Friday hoon, aapke laptop pe. Jo kaam chahiye likho ya voice note bhejo.\n"
        "/stop = chalta kaam roko · /status = kya chal raha hai\n"
        "Delete, commands aur system changes ke liye laptop pe hi Allow dabana padega.")


class TelegramBridge:
    """Long-polls getUpdates in a thread. `on_text(text, reply)` gets each message from the paired
    chat; `reply(str)` answers in that chat. `transcribe(bytes) -> str` turns a voice note into text."""

    def __init__(self, token: Callable[[], str | None], paired: Callable[[], int], set_paired: Callable[[int], None],
                 on_text: Callable[[str, Callable[[str], None]], None], on_stop: Callable[[], str],
                 status: Callable[[], str], transcribe: Callable[[bytes], str] | None,
                 log: Callable[[str, str], None], call: Callable = http_call, get_file: Callable = http_file,
                 sleep: Callable[[float], None] = time.sleep, pairing: Pairing | None = None):
        self.token, self.paired, self.set_paired = token, paired, set_paired
        self.on_text, self.on_stop, self.status, self.transcribe, self.log = on_text, on_stop, status, transcribe, log
        self.call, self.get_file, self.sleep = call, get_file, sleep
        self.pairing = pairing or Pairing()
        self.offset = 0
        self.bot_name = ""
        self.last_error = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- lifecycle
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="telegram", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def check(self) -> str:
        """getMe: returns the bot's @username (raises TelegramError)."""
        tok = self.token()
        if not tok:
            raise TelegramError("Telegram bot token nahi hai (Settings > Telegram).")
        me = self.call(tok, "getMe", {}, 20)
        self.bot_name = me.get("username", "")
        return self.bot_name

    def _run(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            tok = self.token()
            if not tok:
                self.last_error = "no token"
                return
            try:
                ups = self.call(tok, "getUpdates", {"offset": self.offset, "timeout": 45,
                                                    "allowed_updates": ["message"]}, 60) or []
                backoff = 2.0
                self.last_error = ""
                for u in ups:
                    self.offset = max(self.offset, int(u.get("update_id", 0)) + 1)
                    self.handle(u)
            except TelegramError as e:
                self.last_error = str(e)
                if "401" in str(e) or "Unauthorized" in str(e):
                    self.log("error", "Telegram ne bot token reject kiya. Settings > Telegram mein naya token daalo.")
                    return
                if "409" in str(e):  # another program is polling this bot
                    self.log("error", "Is bot ko koi aur app bhi padh raha hai (409). Friday ke liye alag bot banao.")
                    return
                self.sleep(backoff)
                backoff = min(60.0, backoff * 2)
            except Exception as e:  # keep the thread alive
                self.last_error = type(e).__name__
                self.sleep(backoff)

    # ---- one update
    def handle(self, u: dict) -> None:
        inc = parse_update(u)
        if inc is None or not inc.private:
            return
        tok = self.token() or ""
        paired = self.paired()

        def reply(text: str, chat=inc.chat_id) -> None:
            for c in chunks(text):
                try:
                    self.call(tok, "sendMessage", {"chat_id": chat, "text": c}, 30)
                except TelegramError as e:
                    self.last_error = str(e)
                    return

        if inc.chat_id != paired:
            if inc.text and self.pairing.check(inc.text):
                self.set_paired(inc.chat_id)
                self.log("system", f"Telegram jud gaya ({inc.sender or 'aap'}). Ab wahan se kaam bhej sakte ho.")
                reply("✅ Jud gaya! " + HELP)
            return  # strangers get no answer at all
        if inc.text in ("/start", "/help"):
            reply(HELP)
            return
        if inc.text == "/stop":
            reply(self.on_stop() or "Rok diya.")
            return
        if inc.text == "/status":
            reply(self.status() or "Abhi kuch nahi chal raha.")
            return
        text = inc.text
        if inc.voice_file:
            if self.transcribe is None:
                reply("Voice note abhi nahi samajh sakta. Likh ke bhejo.")
                return
            if inc.voice_secs > 120:
                reply("Voice note 2 minute se chhota bhejo.")
                return
            try:
                f = self.call(tok, "getFile", {"file_id": inc.voice_file}, 30)
                data = self.get_file(tok, f.get("file_path", ""))
                if len(data) > MAX_VOICE_BYTES:
                    reply("Voice note bahut bada hai.")
                    return
                text = (self.transcribe(data) or "").strip()
            except Exception as e:
                reply(f"Voice note samajh nahi aaya ({type(e).__name__}). Likh ke bhejo.")
                return
            if not text:
                reply("Voice note mein kuch sunai nahi diya.")
                return
            reply(f"🎙 Suna: {text}")
        if text:
            self.on_text(text, reply)
