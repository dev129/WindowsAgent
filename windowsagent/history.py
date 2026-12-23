"""History (0.7.0): what he asked Friday and what came of it, newest first, shown in Settings > History.
There is no chat panel any more, so this is where an older answer can be read again.
Kept in %APPDATA%\\Friday\\history.json, last MAX items; secrets are masked before saving."""
from __future__ import annotations

import datetime as _dt
import json
import threading
from pathlib import Path

from . import safety

MAX = 200
VIA = {"bar": "type bar", "voice": '"Friday"', "admin": "admin", "reminder": "reminder", "tray": "tray"}


class HistoryStore:
    def __init__(self, folder: Path, now=_dt.datetime.now):
        self.path = Path(folder) / "history.json"
        self.now = now
        self._lock = threading.Lock()
        self._items: list[dict] = self._load()
        self._next = max((int(i.get("id", 0)) for i in self._items), default=0) + 1

    def _load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text("utf-8"))
            return [d for d in data if isinstance(d, dict)][-MAX:] if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._items, ensure_ascii=False, indent=0), "utf-8")
            tmp.replace(self.path)
        except OSError:
            pass  # history is a nice-to-have; never break a task over it

    @staticmethod
    def _clean(text: str, limit: int) -> str:
        return safety.mask_secrets(" ".join(str(text or "").split()))[:limit]

    def add(self, text: str, via: str = "bar", reply: str = "", badge: str = "") -> int:
        with self._lock:
            item = {"id": self._next, "at": self.now().isoformat(timespec="seconds"), "via": via if via in VIA else "bar",
                    "text": self._clean(text, 300), "reply": self._clean(reply, 600), "badge": badge}
            self._next += 1
            self._items.append(item)
            self._items = self._items[-MAX:]
            self._save()
            return item["id"]

    def update(self, item_id: int, reply: str | None = None, badge: str | None = None) -> None:
        with self._lock:
            for it in self._items:
                if it.get("id") == item_id:
                    if reply is not None:
                        it["reply"] = self._clean(reply, 600)
                    if badge is not None:
                        it["badge"] = badge
                    self._save()
                    return

    def items(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return [dict(i) for i in reversed(self._items[-limit:])]

    def clear(self) -> None:
        with self._lock:
            self._items = []
            self._save()


def when_label(iso: str, now: _dt.datetime) -> str:
    """"Today 9:20 AM", "Yesterday 11:40 PM", or "18 Dec 4:05 PM" (Settings text is English, UK)."""
    try:
        t = _dt.datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    clock = t.strftime("%I:%M %p").lstrip("0")
    d = (now.date() - t.date()).days
    return ("Today " if d == 0 else "Yesterday " if d == 1 else t.strftime("%d %b ").lstrip("0")) + clock


def rows(store: HistoryStore, now: _dt.datetime, limit: int = 50) -> list[dict]:
    """For the History page: when, how it came in, what was asked, what came back, a badge."""
    return [{"when": when_label(i.get("at", ""), now), "via": VIA.get(i.get("via"), ""), "text": i.get("text", ""),
             "reply": i.get("reply", ""), "badge": i.get("badge", "")} for i in store.items(limit)]
