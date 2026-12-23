"""1.0 (idea from LearnHarness, own code): topics the user already knows, so answers skip the basics."""
from __future__ import annotations

import re

MAX_TOPICS, MAX_LEN = 40, 60
_SECRETISH = re.compile(r"\b(password|otp|pin|cvv|card|account number|token)\b", re.I)


def parse(text: str) -> list[str]:
    out: list[str] = []
    for raw in re.split(r"[\n,;]", text or ""):
        t = " ".join(raw.strip().lstrip("-•* ").split())[:MAX_LEN]
        if t and not _SECRETISH.search(t) and t.lower() not in (x.lower() for x in out):
            out.append(t)
        if len(out) >= MAX_TOPICS:
            break
    return out


def add(text: str, topic: str) -> tuple[str, bool]:
    items = parse(text)
    topic = " ".join(topic.split())[:MAX_LEN]
    if not topic or _SECRETISH.search(topic) or topic.lower() in (x.lower() for x in items) or len(items) >= MAX_TOPICS:
        return "\n".join(items), False
    items.append(topic)
    return "\n".join(items), True


def rule(text: str) -> str:
    items = parse(text)
    if not items:
        return ""
    return ("The user already knows these well, so don't explain their basics; go straight to the specific answer "
            "or step: " + "; ".join(items) + ".")
