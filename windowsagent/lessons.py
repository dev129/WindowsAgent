"""1.0 (idea from google-research/harness2, own code): when a step fails, Friday keeps one short lesson for
that app and reads it the next time it works there. Built from the failure itself, so no extra model call.
Never holds typed text, passwords or page content: only the tool, the element's kind/label and the reason."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

MAX_PER_APP, MAX_APPS, MAX_LEN = 20, 30, 160
_SECRETISH = re.compile(r"\b(password|passcode|otp|pin|cvv|card|token|key)\b", re.I)


def app_key(app_label: str, process: str) -> str:
    stem = (process or "").lower().removesuffix(".exe")
    return stem or " ".join((app_label or "").lower().split())[:40] or "unknown"


def make_lesson(tool: str, target: str, reason: str) -> str | None:
    """'click on Button "Send" failed: element missing' -> a lesson line, or None when it would hold
    something private."""
    target = " ".join((target or "").split())[:60]
    reason = " ".join((reason or "").split())
    reason = re.sub(r"\s*\(.*$", "", reason)[:80]  # drop long tails such as screens
    if _SECRETISH.search(target) or _SECRETISH.search(reason):
        return None
    if not reason:
        return None
    line = f"{tool}{' on ' + target if target else ''} failed before: {reason}. Try another way first."
    return line[:MAX_LEN]


class Lessons:
    def __init__(self, path: Path, clock=time.time):
        self.path, self.clock = path, clock
        self.data: dict[str, list[dict]] = {}
        try:
            d = json.loads(path.read_text("utf-8"))
            if isinstance(d, dict):
                self.data = {str(k): [x for x in v if isinstance(x, dict) and x.get("text")][-MAX_PER_APP:]
                             for k, v in d.items() if isinstance(v, list)}
        except (OSError, ValueError):
            self.data = {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), "utf-8")
        except OSError:
            pass

    def add(self, app: str, text: str | None) -> bool:
        if not text:
            return False
        items = self.data.setdefault(app, [])
        for it in items:
            if it["text"] == text:
                it["n"] = int(it.get("n", 1)) + 1
                it["t"] = self.clock()
                self._save()
                return False
        items.append({"text": text, "n": 1, "t": self.clock()})
        del items[:-MAX_PER_APP]
        if len(self.data) > MAX_APPS:  # forget the app not seen for longest
            oldest = min(self.data, key=lambda k: max((i.get("t", 0) for i in self.data[k]), default=0))
            self.data.pop(oldest, None)
        self._save()
        return True

    def for_app(self, app: str, limit: int = 5) -> list[str]:
        items = sorted(self.data.get(app, []), key=lambda i: (-int(i.get("n", 1)), -i.get("t", 0)))
        return [i["text"] for i in items[:limit]]

    def block(self, app: str) -> str:
        items = self.for_app(app)
        if not items:
            return ""
        return "Lessons from earlier tries in this app (Friday's own notes):\n" + "\n".join(f"- {x}" for x in items)

    def as_text(self) -> str:
        return "\n".join(f"{a}: {i['text']}" for a, v in sorted(self.data.items()) for i in v)

    def clear(self) -> None:
        self.data = {}
        self._save()
