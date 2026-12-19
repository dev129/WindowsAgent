"""Memory: notes you ask it to keep ("yaad rakhna, mujhe aisle seat pasand hai") and your last
requests, in %APPDATA%\\WindowsAgent\\memory.json. Never stores passwords, OTPs, PINs, card or bank numbers."""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
from pathlib import Path

from . import safety

MAX_NOTES = 200
PROMPT_NOTES = 30
MAX_RECENT = 20

SECRET_WORDS = re.compile(
    r"(password|passwd|passcode|pass ?word|\botp\b|\bpin\b|m-?pin|upi ?pin|\bcvv\b|\bcvc\b|card ?number|"
    r"debit card|credit card|account ?(number|no)|a/c ?no|ifsc|net ?banking|aadhaar|aadhar|\bpan ?(number|card)|"
    r"secret|api ?key|token|पासवर्ड|ओटीपी|पिन)", re.I)


def looks_secret(text: str) -> bool:
    return bool(SECRET_WORDS.search(text or "")) or safety.mask_secrets(text or "") != (text or "")


class MemoryStore:
    def __init__(self, folder: Path):
        self._file = folder / "memory.json"
        self._lock = threading.Lock()
        try:
            d = json.loads(self._file.read_text("utf-8"))
        except (OSError, ValueError):
            d = {}
        self._notes: list[dict] = list(d.get("notes") or [])
        self._recent: list[dict] = list(d.get("recent") or [])

    def _save(self) -> None:
        self._file.write_text(json.dumps({"notes": self._notes, "recent": self._recent},
                                         indent=1, ensure_ascii=False), "utf-8")

    def add(self, note: str) -> tuple[bool, str]:
        note = " ".join((note or "").split())[:300]
        if not note:
            return False, "Kuch likha hi nahi, kya yaad rakhun?"
        if looks_secret(note):
            return False, "Ye password/OTP/PIN/card/bank jaisa lagta hai, isliye main ise save nahi karunga."
        with self._lock:
            if any(n["text"].lower() == note.lower() for n in self._notes):
                return True, "Ye pehle se yaad hai."
            self._notes.append({"text": note, "at": dt.datetime.now().isoformat(timespec="minutes")})
            self._notes = self._notes[-MAX_NOTES:]
            self._save()
        return True, f"Yaad rakh liya: {note}"

    def forget(self, query: str) -> int:
        q = (query or "").lower().strip()
        if not q:
            return 0
        with self._lock:
            keep = [n for n in self._notes if q not in n["text"].lower()]
            n = len(self._notes) - len(keep)
            if n:
                self._notes = keep
                self._save()
        return n

    def notes(self) -> list[str]:
        with self._lock:
            return [n["text"] for n in reversed(self._notes)]

    def log_request(self, text: str) -> None:
        t = safety.mask_secrets(" ".join((text or "").split()))[:200]
        if not t:
            return
        with self._lock:
            self._recent.append({"text": t, "at": dt.datetime.now().isoformat(timespec="minutes")})
            self._recent = self._recent[-MAX_RECENT:]
            try:
                self._save()
            except OSError:
                pass

    def recent(self) -> list[str]:
        with self._lock:
            return [r["text"] for r in self._recent]

    def prompt_block(self) -> str:
        notes = self.notes()[:PROMPT_NOTES]
        recent = self.recent()[-6:-1]  # the current request is the last one; show the five before it
        parts = []
        if notes:
            parts.append("Notes the user asked you to remember (their own words, newest first):\n"
                         + "\n".join(f"- {n}" for n in notes))
        if recent:
            parts.append("The user's previous requests (oldest first), for 'phir se' / 'same as before':\n"
                         + "\n".join(f"- {r}" for r in recent))
        return "\n\n".join(parts)
