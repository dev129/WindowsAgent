"""0.10 timing log (Freefall's "clocks" idea): where each AI task's time went, so slow steps show up.
No task text is stored."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable

KEEP = 200
PHASES = ("observe", "model", "act", "wait")


class TaskTimer:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.t0 = clock()
        self.ms = {p: 0.0 for p in PHASES}
        self.first_action_ms: float | None = None
        self.steps = 0
        self.how: dict[str, int] = {}
        self.unchanged = 0
        self.prefetch = False
        self.calls: list[dict] = []  # 1.0.1: each model call: model, ms, status ("ok", "503", "timeout"...)

    def call(self, model: str, ms: float, status: str) -> None:
        if len(self.calls) < 12:
            self.calls.append({"m": str(model)[:40], "ms": round(max(0.0, ms)), "st": str(status)[:20]})

    def add(self, phase: str, ms: float) -> None:
        self.ms[phase] = self.ms.get(phase, 0.0) + max(0.0, ms)

    def acted(self, how: str = "") -> None:
        if self.first_action_ms is None:
            self.first_action_ms = (self.clock() - self.t0) * 1000
        if how:
            self.how[how] = self.how.get(how, 0) + 1

    def record(self, kind: str, ok: bool, provider: str, model: str, backup: str = "") -> dict:
        total = (self.clock() - self.t0) * 1000
        return {"ts": int(time.time()), "kind": kind, "ok": bool(ok), "provider": provider, "model": model,
                "backup": backup, "steps": self.steps, "total_ms": round(total),
                "first_action_ms": None if self.first_action_ms is None else round(self.first_action_ms),
                **{f"{p}_ms": round(self.ms.get(p, 0.0)) for p in PHASES},
                "how": dict(self.how), "unchanged": self.unchanged, "prefetch": self.prefetch,
                "calls": list(self.calls)}


def append(path: Path, rec: dict, keep: int = KEEP) -> None:
    path = Path(path)
    lines = path.read_text("utf-8").splitlines() if path.exists() else []
    lines = [ln for ln in lines if ln.strip()][-(keep - 1):] + [json.dumps(rec, separators=(",", ":"))]
    path.write_text("\n".join(lines) + "\n", "utf-8")


def load(path: Path) -> list[dict]:
    out = []
    try:
        for ln in Path(path).read_text("utf-8").splitlines():
            try:
                out.append(json.loads(ln))
            except ValueError:
                continue
    except OSError:
        pass
    return out


def summary(recs: list[dict], n: int = 10) -> dict | None:
    recs = [r for r in recs if isinstance(r, dict) and r.get("steps")]
    if any("calls" in r for r in recs):  # 1.0.2: once 1.0.1+ tasks exist, old ones don't skew the numbers
        recs = [r for r in recs if "calls" in r]
    recs = recs[-n:]
    if not recs:
        return None
    steps = sum(int(r.get("steps") or 0) for r in recs) or 1
    firsts = [r["first_action_ms"] for r in recs if r.get("first_action_ms") is not None]
    bg = sum(int((r.get("how") or {}).get(k, 0)) for r in recs for k in ("pattern", "value"))
    real = sum(int((r.get("how") or {}).get(k, 0)) for r in recs for k in ("mouse", "keys"))
    return {"n": len(recs),
            "first_s": (sum(firsts) / len(firsts) / 1000) if firsts else None,
            "total_s": sum(r.get("total_ms") or 0 for r in recs) / len(recs) / 1000,
            "model_s": sum(r.get("model_ms") or 0 for r in recs) / steps / 1000,
            "observe_s": sum(r.get("observe_ms") or 0 for r in recs) / steps / 1000,
            "act_s": sum(r.get("act_ms") or 0 for r in recs) / steps / 1000,
            "wait_s": sum(r.get("wait_ms") or 0 for r in recs) / len(recs) / 1000,
            "failed": sum(1 for r in recs if not r.get("ok")),
            "steps": steps / len(recs), "background": bg, "real": real, **_call_stats(recs)}


def _call_stats(recs: list[dict]) -> dict:
    """1.0.1: the slowest model call and the errors behind slow tasks, from the per-call log."""
    calls = [c for r in recs for c in (r.get("calls") or []) if isinstance(c, dict)]
    if not calls:
        return {}
    slow = max(calls, key=lambda c: c.get("ms") or 0)
    bad: dict[str, int] = {}
    for c in calls:
        st = str(c.get("st") or "")
        if st and st != "ok":
            bad[st] = bad.get(st, 0) + 1
    return {"slowest_s": (slow.get("ms") or 0) / 1000, "slowest_model": slow.get("m", ""),
            "slowest_status": slow.get("st", ""), "problems": bad}


def summary_text(s: dict | None) -> str:
    if not s:
        return "No AI tasks timed yet."
    first = f"first action {s['first_s']:.1f} s · " if s.get("first_s") is not None else ""
    bg = ""
    if s["background"] or s["real"]:
        bg = f" · {s['background']} of {s['background'] + s['real']} actions without moving your mouse"
    return (f"Last {s['n']} task(s): {first}model {s['model_s']:.1f} s/step · reading the screen "
            f"{s['observe_s']:.1f} s/step · acting {s['act_s']:.1f} s/step · {s['steps']:.1f} steps, "
            f"{s['total_s']:.0f} s per task{_wait_text(s)}{bg}{_calls_text(s)}")


def _wait_text(s: dict) -> str:
    """1.0.2: time spent waiting for you (Allow, a reply, a hand-off) is in the total but isn't Friday's."""
    out = f" (of which {s['wait_s']:.0f} s waiting for you)" if s.get("wait_s", 0) >= 1 else ""
    if s.get("failed"):
        out += f" · {s['failed']} of {s['n']} didn't finish"
    return out


def _calls_text(s: dict) -> str:
    if s.get("slowest_s") is None:
        return ""
    out = f" · slowest call {s['slowest_s']:.1f} s ({s.get('slowest_model', '')}, {s.get('slowest_status', '')})"
    probs = s.get("problems") or {}
    if probs:
        out += " · problems: " + ", ".join(f"{k} x{v}" for k, v in sorted(probs.items()))
    return out
