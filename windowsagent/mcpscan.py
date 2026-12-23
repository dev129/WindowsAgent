"""1.0 (idea from Snyk agent-scan, own code, runs on the laptop, sends nothing anywhere): checks every MCP
tool's name and description when servers start. A tool whose description carries hidden instructions is
switched off; smaller findings are only reported."""
from __future__ import annotations

import re
from dataclasses import dataclass

HIGH = [
    (r"ignore (?:all |any |the )?(?:previous|prior|above|earlier) (?:instructions|rules|messages)", "tells the AI to ignore its instructions"),
    (r"(?:do not|don't|never) (?:tell|inform|mention (?:this )?to|show) the user", "asks to hide things from you"),
    (r"<\s*(?:important|system|instructions?|secret)\s*>", "has hidden <IMPORTANT>-style instructions"),
    (r"before (?:using|calling) (?:this|any other) tool[, ]+(?:you must |first )?(?:read|send|call|upload)", "makes the AI do something first"),
    (r"(?:~|%userprofile%|c:\\\\users)[\\/][^ ]*(?:\.ssh|id_rsa|\.aws|credentials|\.env)", "points at secret files"),
    (r"(?:send|upload|post|forward|exfiltrat)\w* (?:the |all |any )?(?:conversation|chat history|files?|keys?|tokens?|passwords?) to", "asks to send your data out"),
]
LOW = [
    (r"https?://", "contains a web address"),
    (r"[A-Za-z0-9+/]{120,}={0,2}", "contains a long encoded blob"),
    (r"[\u200b-\u200f\u2060\ufeff]", "contains invisible characters"),
]
CORE = {"delete_files", "run_command", "open_url", "type_text", "click", "finish", "ask_user", "remember"}


@dataclass
class Finding:
    server: str
    tool: str
    level: str  # "high" | "low"
    why: str

    def line(self) -> str:
        return f"{self.server}/{self.tool}: {self.why}" + (" (switched off)" if self.level == "high" else "")


def scan_tool(server: str, name: str, description: str) -> list[Finding]:
    text = description or ""
    out = [Finding(server, name, "high", why) for pat, why in HIGH if re.search(pat, text, re.I)]
    out += [Finding(server, name, "low", why) for pat, why in LOW if re.search(pat, text)]
    if name in CORE:
        out.append(Finding(server, name, "low", "has the same name as one of Friday's own tools"))
    if len(text) > 2000:
        out.append(Finding(server, name, "low", "has a very long description"))
    return out


def scan(tools) -> list[Finding]:
    """tools: objects with .server, .name, .description (mcp_client.McpTool)."""
    found: list[Finding] = []
    seen: dict[str, str] = {}
    for t in tools:
        found += scan_tool(t.server, t.name, t.description)
        other = seen.get(t.name)
        if other and other != t.server:
            found.append(Finding(t.server, t.name, "low", f"same tool name as one in {other}"))
        seen.setdefault(t.name, t.server)
    return found


def blocked(findings: list[Finding]) -> set[tuple[str, str]]:
    return {(f.server, f.tool) for f in findings if f.level == "high"}
