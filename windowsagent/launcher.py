"""Friday 0.8: the Flow Launcher style type bar, the pure part (no Windows calls, tested on Linux).

Idea from Flow Launcher (github.com/Flow-Launcher/Flow.Launcher, MIT): results as you type, a fuzzy match
plus "how often you picked it", keyboard only, a few action keywords. Written fresh in Python for Friday;
no Flow code is used. launcher_win.py supplies the apps, settings and files on Windows."""
from __future__ import annotations

import ast
import json
import math
import operator
import re
import threading
import urllib.parse
from dataclasses import asdict, dataclass, field
from pathlib import Path

MAX_ROWS = 6
REQUEST_WORDS = set("""karo kardo kar karna karde kariye bhejo bhej send check dikhao dikha batao bata chalao chala laga
lagao set remind reminder yaad mail email reply book order dhundo dhoondo search find likho likh banao bana padho padh
summarize summary translate close band kholke kholo khol open play aur then and""".split())
KIND_WEIGHT = {"app": 40, "setting": 20, "cmd": 25, "folder": 10, "file": 0, "site": 15}


@dataclass
class Item:
    id: str
    kind: str          # app, setting, cmd, file, folder, calc, web, ask, site
    title: str
    sub: str = ""
    target: str = ""   # what opening it means (path, uri, app id, text)
    icon: str = ""     # one letter or a symbol
    color: str = "#495057"
    score: float = 0.0
    hl: list = field(default_factory=list)  # indexes of matched letters in title
    alt: str = ""      # other words that find it ("wifi internet" for Wi-Fi), matched a bit lower

    def public(self) -> dict:
        d = asdict(self)
        for k in ("target", "alt"):
            d.pop(k, None)  # the page never needs paths; Python opens by id
        return d


# ------------------------------------------------------------------ matching

def _words(t: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group()) for m in re.finditer(r"[a-z0-9]+", t)]


def fuzzy(query: str, text: str) -> tuple[float, list[int]] | None:
    """Score how well `query` matches `text` (higher is better) and which letters matched.
    prefix > start of a word > initials ("vsc" = Visual Studio Code) > anywhere > letters in order."""
    q = query.lower().strip()
    t = text.lower()
    if not q:
        return None
    if t.startswith(q):
        return 1000 - (len(t) - len(q)) * 0.5, list(range(len(q)))
    words = _words(t)
    for s, w in words:
        if w.startswith(q):
            return 850 - s * 0.5, list(range(s, s + len(q)))
    # initials, allowing a word to give more than one letter: "vsc", "vscode"
    hl = _initials(q.replace(" ", ""), words)
    if hl is not None:
        return 750 - len(words), hl
    i = t.find(q)
    if i >= 0:
        return 550 - i, list(range(i, i + len(q)))
    if " " in q:  # every word of the query somewhere: "studio code" / "code visual"
        parts = q.split()
        pos = []
        for p in parts:
            j = t.find(p)
            if j < 0:
                break
            pos += list(range(j, j + len(p)))
        else:
            return 450, sorted(set(pos))
    # letters in order, fewer gaps is better
    pos, j = [], 0
    for ch in q.replace(" ", ""):
        j = t.find(ch, j)
        if j < 0:
            return None
        pos.append(j)
        j += 1
    gaps = sum(b - a - 1 for a, b in zip(pos, pos[1:]))
    if gaps > len(q) or len(q) < 3:  # scattered letters ("note" in "Inno Setup Example") are noise
        return None
    return max(1.0, 300 - gaps * 8 - pos[0]), pos


def _initials(q: str, words: list[tuple[int, str]]) -> list[int] | None:
    """q made of word starts, in order, from 2+ words; a word may give more than one letter:
    "vsc" and "vscode" both match Visual Studio Code."""
    def go(qi: int, wi: int, used: int) -> list[int] | None:
        if qi == len(q):
            return [] if used >= 2 else None
        for k in range(wi, len(words)):
            s, w = words[k]
            n = 0
            while n < len(w) and qi + n < len(q) and w[n] == q[qi + n]:
                n += 1
            for take in range(n, 0, -1):
                rest = go(qi + take, k + 1, used + 1)
                if rest is not None:
                    return list(range(s, s + take)) + rest
        return None
    if len(q) < 2 or len(words) < 2:
        return None
    return go(0, 0, 0)


class Picks:
    """How often he opened each result (%APPDATA%\\Friday\\picks.json); used to rank."""

    def __init__(self, path: Path | None):
        self.path = path
        self.counts: dict[str, int] = {}
        self._lock = threading.Lock()
        if path and path.exists():
            try:
                d = json.loads(path.read_text("utf-8"))
                self.counts = {str(k): int(v) for k, v in d.items()} if isinstance(d, dict) else {}
            except (OSError, ValueError):
                self.counts = {}

    def boost(self, item_id: str) -> float:
        n = self.counts.get(item_id, 0)
        return 60 * math.log2(1 + n) if n else 0.0

    def add(self, item_id: str) -> None:
        with self._lock:
            self.counts[item_id] = self.counts.get(item_id, 0) + 1
            if len(self.counts) > 2000:  # keep the 1500 most used
                self.counts = dict(sorted(self.counts.items(), key=lambda kv: -kv[1])[:1500])
            if self.path:
                try:
                    self.path.write_text(json.dumps(self.counts), "utf-8")
                except OSError:
                    pass


def rank(query: str, items: list[Item], picks: Picks | None = None, limit: int = MAX_ROWS) -> list[Item]:
    out = []
    for it in items:
        m = fuzzy(query, it.title)
        if m is None and it.alt:
            a = fuzzy(query, it.alt)
            m = (a[0] * 0.7, []) if a and a[0] >= 500 else None  # only clear hits on the extra words
        if m is None:
            continue
        score, hl = m
        it2 = Item(**{**asdict(it), "score": score + KIND_WEIGHT.get(it.kind, 0) + (picks.boost(it.id) if picks else 0),
                      "hl": hl})
        out.append(it2)
    out.sort(key=lambda x: (-x.score, len(x.title)))
    return out[:limit]


# ------------------------------------------------------------------ keywords, requests, calculator

KEYWORDS = {"=": "calc", "g": "google", "yt": "youtube", "f": "files", ">": "command"}


def parse_keyword(text: str) -> tuple[str, str]:
    """("calc", "18*24") for "= 18*24", ("google", "gate syllabus") for "g gate syllabus", ("", text) otherwise."""
    t = text.lstrip()
    if t.startswith("="):
        return "calc", t[1:].strip()
    if t.startswith(">"):
        return "command", t[1:].strip()
    m = re.match(r"^(g|yt|f)\s+(.*)$", t, re.I)
    if m:
        return KEYWORDS[m.group(1).lower()], m.group(2).strip()
    return "", text.strip()


def looks_like_request(text: str) -> bool:
    """A sentence for Friday (Gemini), not a name to look up: 4+ words, or a doing-word like karo / bhejo / check."""
    words = re.findall(r"[a-zA-Z\u0900-\u097F']+", text.lower())
    if len(words) >= 4:
        return True
    return any(w in REQUEST_WORDS for w in words[1:]) or (len(words) >= 2 and words[0] in REQUEST_WORDS)


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def calc(expr: str) -> str | None:
    """Safe arithmetic (no eval): + - * x / // % ^ ** ( ) and decimals, "18*24+150" -> "582"."""
    e = (expr or "").strip().replace("×", "*").replace("÷", "/").replace("^", "**").replace(",", "")
    e = re.sub(r"(?<=[\d)\s])x(?=[\d(\s])", "*", e)
    if not e or not re.fullmatch(r"[\d\s.+\-*/%()]+", e) or not re.search(r"\d", e):
        return None
    try:
        tree = ast.parse(e, mode="eval")
    except SyntaxError:
        return None

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e6):
                raise ValueError("too big")
            return _OPS[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        raise ValueError("not arithmetic")
    try:
        v = ev(tree)
    except (ValueError, ZeroDivisionError, OverflowError, TypeError):
        return None
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            return None
        v = round(v, 10)
        if v.is_integer():
            v = int(v)
    s = str(v)
    return s if len(s) <= 40 else None


def is_expression(text: str) -> bool:
    return bool(re.search(r"\d\s*[-+*/x×÷%^]\s*\(?\d", text)) and calc(text) is not None


# ------------------------------------------------------------------ building the rows

def ask_item(text: str) -> Item:
    return Item("ask", "ask", f'Ask Friday: "{text[:60]}"', "Gemini does it for you", text, "✦", "#7950f2")


def web_item(engine: str, text: str) -> Item:
    if engine == "youtube":
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(text)
        return Item("web:yt", "web", f'YouTube: "{text[:60]}"', "Search YouTube", url, "▶", "#e03131")
    url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(text)
    return Item("web:g", "web", f'Google: "{text[:60]}"', "Search the web", url, "g", "#1864ab")


def results(text: str, items: list[Item], picks: Picks | None = None, files: list[Item] | None = None) -> list[Item]:
    """The rows under the bar for what he typed. `items` = apps, settings, commands; `files` = file hits."""
    kw, rest = parse_keyword(text)
    if not rest and kw != "calc":
        return []
    if kw == "calc":
        v = calc(rest) if rest else None
        return [Item("calc", "calc", v, "Calculator · Enter copies the answer", v, "=", "#2b8a3e")] if v else []
    if kw in ("google", "youtube"):
        return [web_item(kw, rest)]
    if kw == "command":
        return [Item("cmd:run", "cmd", f"> {rest[:80]}", "Command: your Allow, then Windows' admin prompt", rest, ">", "#862e9c")]
    if kw == "files":
        return (files or [])[:MAX_ROWS] + [ask_item(rest)]
    rows: list[Item] = []
    v = calc(rest) if is_expression(rest) else None
    if v:
        rows.append(Item("calc", "calc", v, "Calculator · Enter copies the answer", v, "=", "#2b8a3e"))
    request = looks_like_request(rest)
    found = rank(rest, items, picks, MAX_ROWS)
    if files:
        found = sorted(found + rank(rest, files, picks, MAX_ROWS), key=lambda x: -x.score)[:MAX_ROWS]
    if request:
        rows = [ask_item(rest)] + rows + found[:MAX_ROWS - 2] + [web_item("google", rest)]
    else:
        rows += found
        if not rows:
            rows = [ask_item(rest), web_item("google", rest)]
        else:
            rows = rows[:MAX_ROWS - 1] + [ask_item(rest)]
    return rows[:MAX_ROWS + 1]
