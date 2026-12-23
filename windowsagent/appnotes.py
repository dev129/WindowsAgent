"""0.10 per-app notes (idea from Freefall): short notes he writes per app, sent to the model only
while that app is the window Friday works in."""
from __future__ import annotations

import re

MAX_APPS, MAX_NOTES, MAX_LEN = 10, 5, 200
BROWSER_PROCS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe"}


def parse(text: str) -> dict[str, list[str]]:
    """"Excel: dates are DD-MM-YYYY" lines -> {"excel": [...]}; extra apps/notes are dropped."""
    out: dict[str, list[str]] = {}
    for raw in (text or "").splitlines():
        line = raw.strip().lstrip("-•* ").strip()
        if ":" not in line:
            continue
        app, note = line.split(":", 1)
        app, note = " ".join(app.lower().split()), " ".join(note.split())[:MAX_LEN]
        if not app or not note or len(app) > 40:
            continue
        if app not in out:
            if len(out) >= MAX_APPS:
                continue
            out[app] = []
        if len(out[app]) < MAX_NOTES:
            out[app].append(note)
    return out


def counts(text: str) -> tuple[int, int, int]:
    """(apps kept, notes kept, lines dropped) for the Settings hint."""
    notes = parse(text)
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    kept = sum(len(v) for v in notes.values())
    return len(notes), kept, max(0, len(lines) - kept)


def _word(key: str, hay: str) -> bool:
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(key) + r"(?![a-z0-9])", hay))


def match(notes: dict[str, list[str]], app_label: str, process: str, title: str = "", url: str = "") -> str | None:
    """The notes key for this window, or None. App name / program first; in a browser, the site."""
    label = (app_label or "").lower()
    stem = (process or "").lower().removesuffix(".exe")
    for key in notes:
        if key in (label, stem) or _word(key, label):
            return key
    if (process or "").lower() in BROWSER_PROCS:
        host = re.sub(r"^[a-z]+://", "", (url or "").lower()).split("/")[0]
        t = (title or "").lower()
        for key in notes:
            k = key.replace(" ", "")
            if (host and (k in host.split(".") or host == k or host.endswith("." + k))) or _word(key, t):
                return key
    return None


def block(key: str, notes: dict[str, list[str]]) -> str:
    items = "\n".join(f"- {n}" for n in notes.get(key, []))
    return f"The user's own notes for {key} (follow them while working in it):\n{items}"
