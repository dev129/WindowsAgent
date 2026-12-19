"""Reminders: "7 baje yaad dila dena", "remind me in 10 minutes to call mummy". Kept in
%APPDATA%\\WindowsAgent\\reminders.json and fired by ReminderService while the app runs.
Time words understood: in/after N minutes/hours, N minute/ghante baad, at 7, 7:30 pm, 7 baje,
subah/dopahar/shaam/raat, kal/tomorrow, aaj/today, 19:45."""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Callable

from . import safety

MISSED_WINDOW = dt.timedelta(hours=12)

_UNIT_MIN = r"(?:min|mins|minute|minutes|minut|mint)"
_UNIT_HR = r"(?:hr|hrs|hour|hours|ghanta|ghante|ghanton)"
_REL = re.compile(
    rf"\b(?:in|after)\s+(\d{{1,3}})\s*({_UNIT_MIN}|{_UNIT_HR})\b"
    rf"|\b(\d{{1,3}})\s*({_UNIT_MIN}|{_UNIT_HR})\s+(?:baad|bad|mein|me|later)\b", re.I)
_DAYPART = r"(subah|savere|morning|dopahar|dupahar|afternoon|shaam|sham|evening|raat|night)"
_ABS = re.compile(
    rf"\b(kal|tomorrow|aaj|today)?\s*(?:{_DAYPART}\s*(?:ko\s*)?)?(?:at\s+)?"
    r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.|baje|bje|o'?clock)?"
    rf"(?:\s*{_DAYPART})?(?:\s*(kal|tomorrow))?\b", re.I)


def _daypart_pm(word: str | None, hour: int) -> bool | None:
    if not word:
        return None
    w = word.lower()
    if w in ("subah", "savere", "morning"):
        return False
    if w in ("dopahar", "dupahar", "afternoon"):
        return hour != 11 and hour <= 12  # dopahar 1/2/3 -> pm; 12 -> noon
    if w in ("shaam", "sham", "evening"):
        return True
    if w in ("raat", "night"):
        return hour >= 6  # raat 9 -> 21; raat 1 -> 1 am
    return None


def parse_when(text: str, now: dt.datetime, daytime: bool = False) -> tuple[dt.datetime, tuple[int, int]] | None:
    """Returns (when, (start, end) of the time words in text) or None if no clear time.
    daytime=True (calendar events): a bare 1-7 o'clock means PM ("kal 3 baje meeting" = 3 PM)."""
    m = _REL.search(text)
    if m:
        n = int(m.group(1) or m.group(3))
        unit = (m.group(2) or m.group(4)).lower()
        if n <= 0:
            return None
        delta = dt.timedelta(hours=n) if re.fullmatch(_UNIT_HR, unit, re.I) else dt.timedelta(minutes=n)
        return (now + delta).replace(microsecond=0), m.span()
    for m in _ABS.finditer(text):
        day1, part1, hh, mm, marker, part2, day2 = m.groups()
        # A bare number ("2 files") is not a time: need a marker, minutes, a day word or a day part.
        if not (marker or mm or part1 or part2 or day1 or day2):
            continue
        if not (marker or mm or part1 or part2):
            # "kal 2" alone is too vague
            continue
        hour, minute = int(hh), int(mm or 0)
        if hour > 23 or minute > 59:
            continue
        marker = (marker or "").lower().replace(".", "")
        part = part1 or part2
        day = (day1 or day2 or "").lower()
        if marker in ("am", "pm"):
            if hour > 12 or hour == 0:
                continue
            hour = hour % 12 + (12 if marker == "pm" else 0)
            fixed = True
        else:
            pm = _daypart_pm(part, hour)
            if hour > 12:
                fixed = True
            elif pm is not None:
                if pm and hour < 12:
                    hour += 12
                elif not pm and hour == 12:
                    hour = 0
                fixed = True
            elif daytime and 1 <= hour <= 7:
                hour += 12
                fixed = True
            else:
                fixed = False
        base = now.date() + (dt.timedelta(days=1) if day in ("kal", "tomorrow") else dt.timedelta())
        cand = dt.datetime.combine(base, dt.time(hour % 24, minute))
        if not fixed:
            # "7 baje": the next 7 o'clock (7 am or 7 pm), whichever comes first after now
            opts = [cand, cand + dt.timedelta(hours=12)] if hour < 12 else [cand]
            future = [c for c in opts if c > now] or [o + dt.timedelta(days=1) for o in opts]
            cand = min(future)
        elif cand <= now and day not in ("aaj", "today", "kal", "tomorrow"):
            cand += dt.timedelta(days=1)
        if cand <= now:
            return None
        return cand, m.span()
    return None


_EDGE_WORDS = {
    "please", "plz", "pls", "mujhe", "muje", "mjhe", "me", "ko", "ki", "ke", "ka", "to", "about", "that",
    "remind", "reminder", "set", "a", "yaad", "dila", "dilana", "dilao", "dena", "do", "karna", "karwa",
    "kar", "ek", "laga", "baje", "bje", "at", "for", "hai", "hain", "na", "dijiye", "dijie", "karo",
    "kal", "aaj", "tomorrow", "today", "pe", "par", "per", "on"}


def clean_text(text: str, span: tuple[int, int]) -> str:
    """The reminder's own words: the time words removed, filler trimmed from both ends only."""
    t = re.sub(r"[,.!?]+", " ", text[:span[0]] + " | " + text[span[1]:])
    parts = [p.split() for p in t.split("|")]
    for words in parts:
        while words and words[0].lower() in _EDGE_WORDS:
            words.pop(0)
        while words and words[-1].lower() in _EDGE_WORDS:
            words.pop()
    return " ".join(" ".join(w) for w in parts if w).strip(" -:")


class ReminderStore:
    def __init__(self, folder: Path):
        self._file = folder / "reminders.json"
        self._lock = threading.Lock()
        try:
            self._items: list[dict] = json.loads(self._file.read_text("utf-8"))
            if not isinstance(self._items, list):
                self._items = []
        except (OSError, ValueError):
            self._items = []

    def _save(self) -> None:
        self._file.write_text(json.dumps(self._items, indent=1, ensure_ascii=False), "utf-8")

    def add(self, text: str, when: dt.datetime) -> dict:
        item = {"id": uuid.uuid4().hex[:8], "text": safety.mask_secrets(text.strip())[:200] or "Reminder",
                "when": when.replace(microsecond=0).isoformat(), "done": False}
        with self._lock:
            self._items.append(item)
            self._save()
        return item

    def pending(self) -> list[dict]:
        with self._lock:
            return sorted((dict(i) for i in self._items if not i.get("done")), key=lambda i: i["when"])

    def due(self, now: dt.datetime) -> list[dict]:
        out = []
        for i in self.pending():
            try:
                w = dt.datetime.fromisoformat(i["when"])
            except ValueError:
                continue
            if w <= now:
                i["missed"] = now - w > dt.timedelta(minutes=2)
                i["too_old"] = now - w > MISSED_WINDOW
                out.append(i)
        return out

    def mark_done(self, rid: str) -> None:
        with self._lock:
            for i in self._items:
                if i.get("id") == rid:
                    i["done"] = True
            # keep the file small: drop done items older than 7 days
            cutoff = (dt.datetime.now() - dt.timedelta(days=7)).isoformat()
            self._items = [i for i in self._items if not (i.get("done") and i.get("when", "") < cutoff)]
            self._save()

    def cancel(self, query: str) -> int:
        q = query.lower().strip()
        n = 0
        with self._lock:
            for i in self._items:
                if not i.get("done") and q and q in i.get("text", "").lower():
                    i["done"] = True
                    n += 1
            self._save()
        return n


class ReminderService:
    """Checks every few seconds; calls fire(item) on its own thread for each due reminder.
    Reminders missed by more than 12 hours (app closed) are dropped quietly."""

    def __init__(self, store: ReminderStore, fire: Callable[[dict], None], every: float = 10.0,
                 now: Callable[[], dt.datetime] = dt.datetime.now):
        self.store, self.fire, self.every, self.now = store, fire, every, now
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> list[dict]:
        fired = []
        for item in self.store.due(self.now()):
            self.store.mark_done(item["id"])
            if item.get("too_old"):
                continue
            try:
                self.fire(item)
            except Exception:
                pass
            fired.append(item)
        return fired

    def start(self) -> None:
        def run():
            while not self._stop.wait(self.every):
                self.tick()
        self.tick()
        self._thread = threading.Thread(target=run, name="reminders", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()


def say_when(when: dt.datetime, now: dt.datetime) -> str:
    day = "aaj" if when.date() == now.date() else ("kal" if when.date() == now.date() + dt.timedelta(days=1)
                                                   else when.strftime("%d %b"))
    return f"{day} {when.strftime('%I:%M %p').lstrip('0')}"
