"""1.0: Allow / Deny from his old Android phone through PhoneBox (ersinkoc/phonebox, MIT). PhoneBox's desktop
agent offers a local MCP tool, ask_on_phone, that shows a question card on the paired phone (Windows only,
at most about 50 seconds). PhoneBox itself says the tool "cannot grant permissions": Friday only uses the
answer as a second way to press its own Allow card. Admin steps (delete, commands) still need a click on the
laptop and Windows' own prompt. The key stays in PhoneBox's file; Friday reads it each time and never saves it."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from .mcp_client import HttpSession, McpError, PROTOCOL, CLIENT_INFO, result_text

ALLOW_WORDS, DENY_WORDS = ("allow", "haan", "yes"), ("deny", "nahi", "no")


def key_path() -> Path:
    return Path(os.environ.get("APPDATA", str(Path.home()))) / "PhoneBox" / "codex-mcp.key"


def pick_args(schema: dict, question: str) -> dict:
    """Fills ask_on_phone's own input schema: the question text and, if it takes them, two choices."""
    props = (schema or {}).get("properties") or {}
    args: dict = {}
    for name, p in props.items():
        n = name.lower()
        t = (p or {}).get("type")
        if t == "string" and any(w in n for w in ("question", "prompt", "text", "message", "title")) and not args.get("_q"):
            args[name] = question
            args["_q"] = name
        elif t == "array" and any(w in n for w in ("option", "choice", "answer")):
            args[name] = ["Allow", "Deny"]
    q = args.pop("_q", None)
    if q is None:
        args["question"] = question
    return args


def answer_of(text: str) -> str | None:
    t = (text or "").strip().lower()
    if not t:
        return None
    first = t.split()[0].strip(".,!:\"'")
    if first in ALLOW_WORDS or t.startswith("allow"):
        return "allow"
    if first in DENY_WORDS or t.startswith("deny"):
        return "deny"
    return None


class PhoneApprover:
    def __init__(self, url: Callable[[], str], read_key: Callable[[], str] | None = None,
                 session_factory: Callable[[str, dict], HttpSession] | None = None):
        self.url, self.read_key = url, read_key or (lambda: key_path().read_text("utf-8").strip())
        self.factory = session_factory or (lambda u, h: HttpSession(u, h))
        self.last_error = ""

    def ask(self, question: str) -> str | None:
        """'allow', 'deny', or None (no phone, no answer in time, PhoneBox off). Never raises."""
        try:
            key = self.read_key()
        except OSError:
            self.last_error = "PhoneBox key file not found (turn on MCP questions in PhoneBox)"
            return None
        if not key:
            return None
        try:
            s = self.factory(self.url(), {"authorization": f"Bearer {key}"})
            s.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": CLIENT_INFO}, timeout=10)
            s.notify("notifications/initialized")
            tools = s.request("tools/list", {}, timeout=10).get("tools") or []
            tool = next((t for t in tools if t.get("name") == "ask_on_phone"), None)
            if tool is None:
                self.last_error = "PhoneBox has no ask_on_phone tool (turn on Ask on the phone)"
                return None
            short = question.split("\nTask:", 1)[0][:300]
            res = s.request("tools/call", {"name": "ask_on_phone",
                                           "arguments": pick_args(tool.get("inputSchema") or {}, "Friday: " + short)}, timeout=60)
            if res.get("isError"):
                self.last_error = result_text(res)[:120]
                return None
            self.last_error = ""
            return answer_of(result_text(res))
        except (McpError, OSError, ValueError) as e:
            self.last_error = str(e)[:120]
            return None
