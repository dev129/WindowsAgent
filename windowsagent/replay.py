"""1.0.1: replay of finished tasks ("yaad se"). When a desktop task finishes well, the actions it took are
kept by the elements' names (not their ids), so the same request next time runs without any AI call.
Each replayed step still goes through AgentLoop.execute (safety gate, Allow cards, sensitive-window
hand-off). If an element can't be found or a step fails, the AI loop takes over from that window.

What is never kept: tasks that needed an Allow, a hand-off or a question to him; tasks with a step
outside the plain input tools; hidden or sensitive fields; typed text with a masked secret; answers that
read something off the screen (digits, long answers, question-style requests); "this window" requests.
Saying "fresh" (e.g. "fresh: youtube pe lofi chalao") skips the replay once.
Stored in %APPDATA%\\Friday\\replays.json. No passwords: typed text is masked before it is kept."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import safety
from .instant import normalize

KEEP = 40
MAX_STEPS = 12
MAX_MISSES = 2
ATOMIC = {"open_app", "open_url", "click", "type_text", "press_keys", "scroll", "wait"}
NEUTRAL = {"do_steps", "read_screen", "list_windows", "finish"}  # do_steps' own steps are recorded one by one
ELEMENT_TOOLS = {"click": "element_id", "type_text": "element_id", "scroll": "element_id"}
_ASK = re.compile(r"\?|\b(kya|kitna|kitne|kitni|kaun|kaunsa|kab|kahan|kyu|kyun|kaise|batao|bata|what|which|who|"
                  r"when|where|why|how|tell|check|dekho|dekh|padho|read|weather|mausam|score|price|rate|news)\b")
_HERE = re.compile(r"\b(this|that|here|yeh|ye|yah|isko|isse|ise|iska|iski|is|yahan|yaha|wahan|abhi wala|current)\b")
_PERSONAL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)|\d{6,}")
OPENERS = {"open_app", "open_url"}  # these bring their own window to the front; every other step needs the same app
_FRESH = re.compile(r"^\s*(?:fresh|naye se|nayi tarah se)\s*[:,-]?\s*", re.I)


def key_for(task: str) -> str:
    return normalize(task)


def wants_fresh(task: str) -> tuple[bool, str]:
    """("fresh: X") -> (True, "X")."""
    m = _FRESH.match(task or "")
    if m and m.end() < len(task):
        return True, task[m.end():].strip()
    return False, task


def _private(text: str) -> bool:
    """A secret, an email, a phone number or a long number: never written to replays.json."""
    t = str(text or "")
    return safety.mask_secrets(t) != t or "•" in t or bool(_PERSONAL.search(t))


def task_cacheable(task: str) -> bool:
    k = key_for(task)
    return bool(k) and len(k) <= 120 and not _ASK.search(k) and not _HERE.search(k) and not _private(task)


def summary_reusable(summary: str) -> bool:
    s = (summary or "").strip()
    return bool(s) and len(s) <= 100 and not re.search(r"\d", s)


def describe(el) -> dict | None:
    """How to find an element again on a new screen, or None if it can't be found safely."""
    if el is None or el.is_password or el.is_secret:
        return None
    name = (el.name or "").strip()
    aid = (el.automation_id or "").strip()
    if not name and not aid:
        return None
    return {"ctype": el.ctype, "name": name[:120], "aid": aid[:80]}


def find(screen, d: dict):
    """The element on `screen` that matches a description: same type and name, else same automation id."""
    if screen is None or not d:
        return None
    els = list(getattr(screen, "elements", []) or [])
    if d.get("name"):
        same = [e for e in els if e.ctype == d.get("ctype") and (e.name or "").strip() == d["name"]]
        if len(same) == 1:
            return same[0]
        if len(same) > 1:
            return None  # several "Delete" buttons: not sure which one, the AI decides
    if d.get("aid"):
        same = [e for e in els if e.ctype == d.get("ctype") and (e.automation_id or "").strip() == d["aid"]]
        if len(same) == 1:
            return same[0]
    return None


@dataclass
class Recorder:
    """Collects one task's actions while the AI loop runs."""
    steps: list = field(default_factory=list)
    poisoned: str = ""  # why this task can't be kept ("" = still fine)
    app: str = ""

    def poison(self, why: str) -> None:
        if not self.poisoned:
            self.poisoned = why

    def add(self, tool: str, inp: dict, screen, ok: bool) -> None:
        if self.poisoned:
            return
        if tool in NEUTRAL:
            return
        if tool not in ATOMIC:
            self.poison(f"tool {tool}")
            return
        if not ok:
            return  # a failed step the model recovered from is not part of the recipe
        step: dict = {"tool": tool, "inp": {k: v for k, v in (inp or {}).items() if k != "element_id"}}
        if any(isinstance(v, str) and _private(v) for v in step["inp"].values()):
            self.poison("private text")
            return
        if tool not in OPENERS:
            proc = (getattr(screen, "process", "") or "").lower() if screen is not None else ""
            if not proc:
                self.poison("unknown window")
                return
            step["proc"] = proc
        key = ELEMENT_TOOLS.get(tool)
        if key and (inp or {}).get(key) not in (None, "", 0, "0"):
            try:
                el = screen.element(int(inp.get(key))) if screen is not None else None
            except (TypeError, ValueError):
                el = None
            d = describe(el)
            if d is None:
                self.poison("element can't be found again")
                return
            step["el"] = d
            if not self.app and screen is not None:
                self.app = getattr(screen, "process", "") or ""
        if tool == "type_text" and len(str((inp or {}).get("text", ""))) > 200:
            self.poison("typed text")
            return
        if len(self.steps) >= MAX_STEPS:
            self.poison("too many steps")
            return
        self.steps.append(step)


class ReplayStore:
    def __init__(self, folder: Path, clock=time.time):
        self.path = Path(folder) / "replays.json"
        self.clock = clock
        self._d: dict = self._load()

    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text("utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._d, ensure_ascii=False, indent=1), "utf-8")
        except OSError:
            pass

    def get(self, task: str) -> dict | None:
        e = self._d.get(key_for(task))
        return e if isinstance(e, dict) and e.get("steps") else None

    def keep(self, task: str, rec: Recorder, summary: str) -> bool:
        if rec.poisoned or not rec.steps or not task_cacheable(task) or not summary_reusable(summary):
            return False
        self._d[key_for(task)] = {"task": task.strip()[:200], "steps": rec.steps, "summary": summary.strip(),
                                  "app": rec.app, "ts": int(self.clock()), "hits": 0, "misses": 0}
        if len(self._d) > KEEP:  # drop the oldest
            for k in sorted(self._d, key=lambda k: self._d[k].get("ts", 0))[: len(self._d) - KEEP]:
                self._d.pop(k, None)
        self._save()
        return True

    def hit(self, task: str) -> None:
        e = self._d.get(key_for(task))
        if e:
            e["hits"] = int(e.get("hits", 0)) + 1
            e["misses"] = 0
            e["ts"] = int(self.clock())
            self._save()

    def miss(self, task: str) -> None:
        k = key_for(task)
        e = self._d.get(k)
        if e:
            e["misses"] = int(e.get("misses", 0)) + 1
            if e["misses"] >= MAX_MISSES:
                self._d.pop(k, None)
            self._save()

    def forget(self, task: str) -> None:
        if self._d.pop(key_for(task), None) is not None:
            self._save()

    def clear(self) -> None:
        self._d = {}
        self._save()

    def count(self) -> int:
        return len(self._d)
