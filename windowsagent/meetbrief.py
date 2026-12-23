"""1.0 (idea from nod): a short brief a few minutes before each meeting: what, when, where, who, the agenda,
and related mails when the Google Workspace MCP server is connected. Read-only; nothing is sent."""
from __future__ import annotations

import datetime as dt
import re


def due(events, now: dt.datetime, minutes: int, done: set[str]) -> list:
    """Events that start within `minutes` from now and haven't had a brief yet."""
    if minutes <= 0:
        return []
    out = []
    for e in events:
        if e.all_day or e.start is None or e.id in done:
            continue
        start = e.start.replace(tzinfo=None) if e.start.tzinfo else e.start
        if now <= start <= now + dt.timedelta(minutes=minutes):
            out.append(e)
    return out


def _clean(s: str, n: int) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = re.sub(r"https?://\S+", "(link)", s)
    return " ".join(s.split())[:n]


def brief(e, now: dt.datetime, mails: list[str] | None = None) -> str:
    raw = getattr(e, "raw", {}) or {}
    start = e.start.replace(tzinfo=None) if e.start and e.start.tzinfo else e.start
    mins = max(0, round((start - now).total_seconds() / 60)) if start else 0
    lines = [f"{mins} min mein: {e.title} ({e.line().split(': ', 1)[0]})"]
    if raw.get("location"):
        lines.append("Jagah: " + _clean(raw["location"], 80))
    people = [a.get("displayName") or a.get("email", "").split("@")[0] for a in raw.get("attendees") or []
              if not a.get("self")]
    if people:
        lines.append("Saath mein: " + ", ".join(p for p in people[:6] if p) + (f" +{len(people) - 6}" if len(people) > 6 else ""))
    if raw.get("description"):
        lines.append("Agenda: " + _clean(raw["description"], 200))
    if raw.get("hangoutLink") or "meet.google.com" in (raw.get("description") or ""):
        lines.append("Google Meet link calendar event mein hai.")
    if mails:
        lines.append("Related mails: " + "; ".join(_clean(m, 70) for m in mails[:3]))
    return "\n".join(lines)


def mail_tool(mcp) -> str | None:
    """A read-only Gmail search tool from a connected MCP server, if there is one."""
    if mcp is None:
        return None
    for name, t in getattr(mcp, "_by_model", {}).items():
        n = (t.name or "").lower()
        if ("gmail" in n or "mail" in n) and "search" in n:
            return name
    return None


def subjects(text: str) -> list[str]:
    out = []
    for line in (text or "").splitlines():
        m = re.search(r"(?:subject|title)\W+(.+)", line, re.I)
        if m:
            out.append(m.group(1).strip().strip('",'))
    return out[:3]
