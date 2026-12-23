"""Plain questions and web searches (0.9, his option B). These are answered without looking at the
screen: NVIDIA first when he has saved an NVIDIA key, then Gemini (with Google Search), then Ollama
if it is installed. Anything that might touch an app, a file, his mail or the system stays on the
Gemini desktop loop. Pure logic plus small HTTP helpers that tests replace."""
from __future__ import annotations

import html
import ipaddress
import json
import re
import socket
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from . import secrets_mask, tools
from .llm import ApiError, Cancelled, LlmClient

# --------------------------------------------------------------------------------- routing

_DESK = re.compile(
    r"\b(open|kholo|khol|kholna|close|band\s+karo|click|tap|press|type|scroll|select|zoom|screenshot|print|"
    r"mail|gmail|email|e-mail|inbox|whatsapp|telegram|notepad|word|excel|powerpoint|ppt|chrome|edge|browser|tab|"
    r"window|screen|file|files|folder|download|downloads|desktop|settings|setting|calendar|meeting|event|reminder|"
    r"yaad|alarm|timer|volume|brightness|wifi|bluetooth|youtube|play|song|gaana|gana|music|app|install|uninstall|"
    r"delete|hatao|remove|move|copy|paste|rename|save|send|bhejo|bhej|reply|forward|book|order|buy|kharido|pay|"
    r"login|log\s+in|sign\s+in|this|these|here|isko|ise|isme|is\s+page|yahan|yaha|yeh|ye|pdf|doc|docx|slide|"
    r"sheet|form|fill|bharo|run|chalao|command|powershell|cmd|terminal|shutdown|restart|lock|battery|"
    r"mausam|weather|brief)\b", re.I)
_QUESTION = re.compile(
    r"\b(kya|kaun|kaunsa|kaunsi|kaise|kaisa|kaisi|kyu|kyun|kyon|kab|kahan|kaha|kitna|kitne|kitni|what|who|whom|"
    r"whose|how|why|when|where|which|explain|samjhao|samjha|batao|bata|btao|meaning|matlab|define|definition|"
    r"difference|farak|fark|compare|vs|versus|tell\s+me|search|dhundo\s+(?:online|web|internet)|google\s+karo|"
    r"latest|news|summary|summarize|translate|anuvad|formula|ka\s+matlab|is|are|can|does|do|should)\b", re.I)


def is_plain_question(text: str) -> bool:
    """True only when the request clearly needs no app, file, window or system: a question with no
    desktop words. Unsure means False (the desktop loop handles it, as before 0.9)."""
    t = (text or "").strip()
    if not t or len(t) > 600:
        return False
    if t.startswith("?"):
        return True
    if _DESK.search(t):
        return False
    return bool(_QUESTION.search(t)) or t.endswith("?")


def strip_force(text: str) -> str:
    return text[1:].strip() if (text or "").startswith("?") else (text or "").strip()


# --------------------------------------------------------------------------------- web helpers

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Friday/0.9"


@dataclass
class Hit:
    title: str
    url: str
    snippet: str = ""


def http_get(url: str, timeout: float = 15.0, max_bytes: int = 1_500_000) -> tuple[int, str, str]:
    """Returns (status, content-type, text). Only http(s) to public addresses."""
    if not public_url(url):
        return 0, "", ""
    r = urllib.request.Request(url, headers={"user-agent": UA, "accept-language": "en-IN,en;q=0.8,hi;q=0.6"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            ctype = resp.headers.get("content-type", "")
            raw = resp.read(max_bytes)
            cs = resp.headers.get_content_charset() or "utf-8"
            return resp.status, ctype, raw.decode(cs, "replace")
    except urllib.error.HTTPError as e:
        return e.code, "", ""
    except Exception:
        return 0, "", ""


def public_url(url: str) -> bool:
    try:
        u = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    host = u.hostname
    if host in ("localhost",) or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return True  # let the request fail by itself
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


_RESULT = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=<a[^>]+class="result__a"|$)', re.S)
_SNIP = re.compile(r'class="result__snippet"[^>]*>(.*?)</a>', re.S)
_TAG = re.compile(r"<[^>]+>")


def _clean(s: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", s or "")).split())


def parse_ddg(page: str, limit: int = 5) -> list[Hit]:
    hits: list[Hit] = []
    for href, title, rest in _RESULT.findall(page or ""):
        url = html.unescape(href)
        if url.startswith("//"):
            url = "https:" + url
        q = urllib.parse.urlparse(url)
        if "duckduckgo.com" in (q.hostname or "") and q.path.startswith("/l/"):
            url = urllib.parse.parse_qs(q.query).get("uddg", [""])[0]
        if not url.startswith("http") or "duckduckgo.com/y.js" in url:
            continue  # ads
        sn = _SNIP.search(rest)
        hits.append(Hit(_clean(title), url, _clean(sn.group(1)) if sn else ""))
        if len(hits) >= limit:
            break
    return hits


_LITE = re.compile(r"""<a[^>]+href=["']([^"']+)["'][^>]*class=["']result-link["'][^>]*>(.*?)</a>(.*?)(?=<a[^>]*result-link|$)""", re.S)
_LITE_SNIP = re.compile(r"""class=["']result-snippet["'][^>]*>(.*?)</td>""", re.S)


def parse_ddg_lite(page: str, limit: int = 5) -> list[Hit]:
    hits: list[Hit] = []
    for href, title, rest in _LITE.findall(page or ""):
        url = html.unescape(href)
        if url.startswith("//"):
            url = "https:" + url
        q = urllib.parse.urlparse(url)
        if "duckduckgo.com" in (q.hostname or "") and q.path.startswith("/l/"):
            url = urllib.parse.parse_qs(q.query).get("uddg", [""])[0]
        if not url.startswith("http") or "duckduckgo.com/y.js" in url:
            continue
        sn = _LITE_SNIP.search(rest)
        hits.append(Hit(_clean(title), url, _clean(sn.group(1)) if sn else ""))
        if len(hits) >= limit:
            break
    return hits


def web_search(query: str, get: Callable = http_get, limit: int = 5) -> list[Hit]:
    """DuckDuckGo's HTML page, then its lite page. DuckDuckGo sometimes answers 202 (a "are you a
    bot" page) to automated searches; then the caller moves on to Gemini with Google Search."""
    q = urllib.parse.urlencode({"q": query, "kl": "in-en"})
    codes = []
    for url, parse in (("https://html.duckduckgo.com/html/?" + q, parse_ddg),
                       ("https://lite.duckduckgo.com/lite/?" + q, parse_ddg_lite)):
        code, _, text = get(url)
        codes.append(code)
        if code == 200:
            hits = parse(text, limit)
            if hits:
                return hits
    raise ApiError(codes[-1], "search_failed", f"web search failed ({'/'.join(map(str, codes))})")


def page_text(raw: str, limit: int = 6000) -> str:
    s = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header|form)[^>]*>.*?</\1>", " ", raw or "")
    s = re.sub(r"(?i)<\s*(br|p|div|li|h[1-6]|tr)[^>]*>", "\n", s)
    s = html.unescape(_TAG.sub(" ", s))
    lines = [" ".join(x.split()) for x in s.splitlines()]
    text = "\n".join(x for x in lines if len(x) > 2)
    return text[:limit]


# --------------------------------------------------------------------------------- answering

ASK_PROMPT = """You are Friday, a friendly assistant on the user's Windows laptop. Answer the user's question directly.
- Keep it short: 2-6 sentences, or a short list. It is shown in a small bar and may be read aloud.
- For anything recent, changing, or that you are not sure of, call web_search first, then read_page on the best
  result if the snippets are not enough. Say where the answer came from (site name) in a few words.
- Never ask for or repeat passwords, OTPs, card or account numbers. "[hidden …]" marks something hidden on purpose.
- Today is {today}."""

ASK_TOOLS = [
    {"name": "web_search", "description": "Search the web (DuckDuckGo). Returns up to 5 results with title, URL and snippet.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "read_page", "description": "Read the text of one page from the latest web_search results.",
     "input_schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
]


@dataclass
class Answer:
    text: str
    by: str  # which model answered: "NVIDIA", "Gemini", "Ollama"
    sources: list[str] = field(default_factory=list)
    hidden: int = 0  # secrets masked before sending
    notes: list[str] = field(default_factory=list)  # why an earlier model in the chain was skipped


class Asker:
    """Runs one question through the chain. `nvidia`/`gemini`/`ollama` are LlmClients or None."""

    MAX_TURNS = 5

    def __init__(self, nvidia: LlmClient | None, gemini_grounded: Callable[[str, str], tuple[str, list[str]]] | None,
                 ollama: LlmClient | None, language: str = "hinglish", custom: str = "",
                 search: Callable = web_search, get: Callable = http_get, today: str = ""):
        self.nvidia, self.gemini_grounded, self.ollama = nvidia, gemini_grounded, ollama
        self.language, self.custom = language, custom
        self.search, self.get, self.today = search, get, today
        self._cancel = False
        self._search_down = False

    def cancel(self) -> None:
        self._cancel = True
        for c in (self.nvidia, self.ollama):
            if c is not None:
                c.cancel()

    def system(self) -> str:
        parts = [ASK_PROMPT.format(today=self.today or "unknown"), tools.language_rule(self.language)]
        c = tools.custom_rule(self.custom)
        if c:
            parts.append(c)
        return "\n\n".join(parts)

    def answer(self, question: str) -> Answer:
        q, hidden = secrets_mask.mask(strip_force(question))
        notes: list[str] = []
        if self.nvidia is not None:
            try:
                a = self._tool_loop(self.nvidia, q)
                a.hidden, a.notes = hidden, notes
                return a
            except Cancelled:
                raise
            except ApiError as e:
                notes.append(f"NVIDIA: {short_reason(e)}")
        if self.gemini_grounded is not None:
            try:
                text, src = self.gemini_grounded(self.system(), q)
                if text.strip():
                    return Answer(text.strip(), "Gemini", src, hidden, notes)
                notes.append("Gemini: empty answer")
            except Cancelled:
                raise
            except ApiError as e:
                notes.append(f"Gemini: {short_reason(e)}")
        if self.ollama is not None:
            try:
                r = self.ollama.create_message({"system": self.system(), "max_tokens": 700,
                                                "messages": [{"role": "user", "content": [{"type": "text", "text": q}]}]})
                text = "\n".join(b.get("text", "") for b in r.get("content") or [] if b.get("type") == "text").strip()
                if text:
                    return Answer(text, "Ollama", [], hidden, notes + ["(offline model, no web search)"])
            except Cancelled:
                raise
            except ApiError as e:
                notes.append(f"Ollama: {short_reason(e)}")
        if not notes:
            raise ApiError(0, "no_api_key", "Jawab ke liye Settings mein Gemini (ya NVIDIA) API key daalo.")
        raise ApiError(0, "all_failed", "Koi model jawab nahi de paaya: " + "; ".join(notes))

    def _tool_loop(self, client: LlmClient, q: str) -> Answer:
        msgs: list[dict] = [{"role": "user", "content": [{"type": "text", "text": q}]}]
        seen: dict[str, Hit] = {}
        used: list[str] = []
        for _ in range(self.MAX_TURNS):
            if self._cancel:
                raise Cancelled()
            r = client.create_message({"system": self.system(), "tools": ASK_TOOLS, "max_tokens": 1500,
                                       "messages": msgs})
            content = r.get("content") or []
            msgs.append({"role": "assistant", "content": content})
            calls = [b for b in content if b.get("type") == "tool_use"]
            if not calls:
                text = "\n".join(b.get("text", "") for b in content if b.get("type") == "text").strip()
                if not text:
                    raise ApiError(0, "empty", "empty answer")
                return Answer(text, client.name, used[:3])
            results = []
            for c in calls[:3]:
                results.append(self._run_tool(c, seen, used))
            if self._search_down and not seen:
                # search is blocked (or offline): let Gemini answer with Google Search instead
                raise ApiError(0, "search_down", "web search not available")
            msgs.append({"role": "user", "content": results})
        raise ApiError(0, "too_many_steps", "too many search steps")

    def _run_tool(self, c: dict, seen: dict, used: list) -> dict:
        name, inp = c.get("name"), c.get("input") or {}
        try:
            if name == "web_search":
                query = secrets_mask.mask_text(str(inp.get("query") or ""))[:200]
                try:
                    hits = self.search(query)
                except ApiError:
                    self._search_down = True
                    raise
                for h in hits:
                    seen[h.url] = h
                out = "\n".join(f"{i + 1}. {h.title}\n   {h.url}\n   {h.snippet}" for i, h in enumerate(hits))
                return _result(c["id"], out or "No results.", False)
            if name == "read_page":
                url = str(inp.get("url") or "")
                if url not in seen:  # only pages from this question's own search results
                    return _result(c["id"], "Only URLs from the latest web_search results can be read.", True)
                code, ctype, raw = self.get(url)
                if code != 200:
                    return _result(c["id"], f"Could not read the page ({code}).", True)
                if url not in used:
                    used.append(url)
                text = page_text(raw) if "html" in ctype or "<" in raw[:200] else raw[:6000]
                return _result(c["id"], text or "(empty page)", False)
        except ApiError as e:
            return _result(c["id"], f"Failed: {e}", True)
        return _result(c["id"], f"Unknown tool {name}", True)


def _result(tid: str, text: str, err: bool) -> dict:
    return {"type": "tool_result", "tool_use_id": tid, "content": [{"type": "text", "text": text}], "is_error": err}


def short_reason(e: ApiError) -> str:
    if e.status in (401, 403):
        return "key rejected"
    if e.status == 429:
        return "limit reached"
    if e.type == "search_down":
        return "web search blocked"
    if e.status == 0:
        return "not reachable" if e.type == "connection_error" else str(e)[:80]
    return f"error {e.status}"


# --------------------------------------------------------------------------------- Gemini + Google Search

def gemini_grounded(post: Callable, model: Callable[[], str], key: Callable[[], str | None]):
    """Returns f(system, question) -> (text, sources) using Gemini's built-in Google Search tool.
    `post(model, key, req)` is GeminiClient._post."""
    def run(system: str, q: str) -> tuple[str, list[str]]:
        k = key()
        if not k:
            raise ApiError(0, "no_api_key", "no Gemini key")
        req = {"systemInstruction": {"parts": [{"text": system}]},
               "contents": [{"role": "user", "parts": [{"text": q}]}],
               "tools": [{"google_search": {}}],
               "generationConfig": {"maxOutputTokens": 1200, "temperature": 0.3}}
        code, text, _ = post(model(), k, req)
        if not 200 <= code < 300:
            try:
                msg = (json.loads(text).get("error") or {}).get("message", "")
            except (ValueError, AttributeError):
                msg = text[:200]
            raise ApiError(code, f"http_{code}", msg)
        g = json.loads(text)
        cand = (g.get("candidates") or [{}])[0] or {}
        parts = ((cand.get("content") or {}).get("parts")) or []
        out = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        src = []
        for ch in ((cand.get("groundingMetadata") or {}).get("groundingChunks") or [])[:3]:
            w = ch.get("web") or {}
            if w.get("title") or w.get("uri"):
                src.append(w.get("title") or w.get("uri"))
        return out, src
    return run


def format_answer(a: Answer) -> str:
    s = a.text.strip()
    if a.sources:
        names = []
        for x in a.sources[:3]:
            host = urllib.parse.urlparse(x).hostname if x.startswith("http") else x
            host = (host or x).removeprefix("www.")
            if host not in names:
                names.append(host)
        s += "\n\nSource: " + ", ".join(names)
    return s
