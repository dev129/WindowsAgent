"""MCP (Model Context Protocol) client: lets the agent use tools from MCP servers you add, the same
servers Claude Desktop and other apps use (filesystem, GitHub, Notion, Playwright browser, …).

Config: %APPDATA%\\WindowsAgent\\mcp.json, same shape as Claude Desktop's:

    {"mcpServers": {
        "files": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:\\\\Users\\\\me\\\\Documents"]},
        "remote": {"url": "https://example.com/mcp", "headers": {"Authorization": "Bearer ..."}},
        "old":   {"command": "...", "disabled": true}
    }}

Local servers run as child processes (stdio, newline-delimited JSON-RPC); "url" servers use
streamable HTTP. Every tool becomes a model tool named mcp_<server>__<tool>. Safety, in code:
- a tool that the server does not mark read-only (annotations.readOnlyHint) needs your Allow each call;
- results are masked for secrets, cut to 8,000 characters and handed to the model as data.
Each local server is a separate process (Node servers take roughly 50-100 MB of RAM), so keep a few."""
from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import safety

PROTOCOL = "2025-06-18"
CLIENT_INFO = {"name": "Friday", "version": "1.0.1"}
MAX_RESULT = 8000
MAX_TOOLS = 60  # keeps the request small for the model


class McpError(Exception):
    pass


@dataclass
class McpTool:
    server: str
    name: str
    description: str
    schema: dict
    read_only: bool
    model_name: str = ""


def model_name(server: str, tool: str) -> str:
    clean = lambda s: re.sub(r"[^A-Za-z0-9_]", "_", s)  # noqa: E731
    return ("mcp_" + clean(server) + "__" + clean(tool))[:64]


def clean_schema(s) -> dict:
    """Keeps what Gemini's function schema understands; anything odd becomes a plain object."""
    if not isinstance(s, dict):
        return {"type": "object", "properties": {}}
    out = {}
    for k, v in s.items():
        if k in ("$schema", "additionalProperties", "$id", "$defs", "definitions", "default", "examples",
                 "title", "format", "pattern", "const", "oneOf", "anyOf", "allOf", "not"):
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {pk: clean_schema(pv) for pk, pv in v.items()}
        elif k == "items":
            out[k] = clean_schema(v)
        elif k == "type" and isinstance(v, list):
            out[k] = next((t for t in v if t != "null"), "string")
        else:
            out[k] = v
    if out.get("type") == "object" and "properties" not in out:
        out["properties"] = {}
    if "type" not in out:
        out["type"] = "object" if "properties" in out else "string"
    return out


def result_text(res: dict) -> str:
    parts = []
    for c in res.get("content") or []:
        if c.get("type") == "text":
            parts.append(str(c.get("text", "")))
        elif c.get("type") == "resource":
            r = c.get("resource") or {}
            parts.append(str(r.get("text") or f"[resource {r.get('uri', '')}]"))
        else:
            parts.append(f"[{c.get('type', 'item')} omitted]")
    if not parts and res.get("structuredContent") is not None:
        parts.append(json.dumps(res["structuredContent"], ensure_ascii=False))
    text = safety.mask_secrets("\n".join(parts).strip()) or "(empty result)"
    if len(text) > MAX_RESULT:
        text = text[:MAX_RESULT] + f"\n… (cut, {len(text) - MAX_RESULT} more characters)"
    return text


# ---------------------------------------------------------------------- transports

class _Session:
    def request(self, method: str, params: dict | None = None, timeout: float = 30) -> dict: ...
    def notify(self, method: str, params: dict | None = None) -> None: ...
    def close(self) -> None: ...


class StdioSession(_Session):
    def __init__(self, command: str, args: list[str], env: dict | None = None, cwd: str | None = None):
        exe = shutil.which(command) or command
        full_env = dict(os.environ)
        full_env.update({str(k): str(v) for k, v in (env or {}).items()})
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        try:
            self.proc = subprocess.Popen([exe, *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, env=full_env, cwd=cwd, creationflags=flags)
        except OSError as e:
            raise McpError(f"could not start '{command}': {e}") from e
        self._ids = itertools.count(1)
        self._waiting: dict[int, tuple[threading.Event, list]] = {}
        self._lock = threading.Lock()
        self._dead = False
        threading.Thread(target=self._read, name="mcp-read", daemon=True).start()

    def _read(self) -> None:
        for raw in self.proc.stdout:  # type: ignore[union-attr]
            try:
                msg = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue  # servers sometimes print logs to stdout
            if not isinstance(msg, dict) or "id" not in msg or "method" in msg:
                if isinstance(msg, dict) and "method" in msg and "id" in msg:
                    self._send({"jsonrpc": "2.0", "id": msg["id"],
                                "error": {"code": -32601, "message": "not supported by this client"}})
                continue
            with self._lock:
                w = self._waiting.pop(msg.get("id"), None)
            if w:
                w[1].append(msg)
                w[0].set()
        with self._lock:  # process ended: wake everyone
            self._dead = True
            for ev, box in self._waiting.values():
                box.append({"error": {"message": "server exited"}})
                ev.set()
            self._waiting.clear()

    def _send(self, msg: dict) -> None:
        try:
            self.proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))  # type: ignore[union-attr]
            self.proc.stdin.flush()  # type: ignore[union-attr]
        except (OSError, ValueError) as e:
            raise McpError(f"server not reachable: {e}") from e

    def request(self, method, params=None, timeout=30):
        i = next(self._ids)
        ev, box = threading.Event(), []
        with self._lock:
            if self._dead:
                raise McpError("server exited")
            self._waiting[i] = (ev, box)
        self._send({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}})
        if not ev.wait(timeout):
            with self._lock:
                self._waiting.pop(i, None)
            raise McpError(f"{method} timed out after {int(timeout)} s")
        msg = box[0]
        if "error" in msg:
            raise McpError(str((msg["error"] or {}).get("message") or msg["error"]))
        return msg.get("result") or {}

    def notify(self, method, params=None):
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def close(self):
        try:
            self.proc.terminate()
        except OSError:
            pass


class HttpSession(_Session):
    """Streamable HTTP: POST JSON-RPC, answer as JSON or as one SSE stream."""

    def __init__(self, url: str, headers: dict | None = None, post: Callable | None = None):
        self.url, self.headers = url, dict(headers or {})
        self.session_id: str | None = None
        self._ids = itertools.count(1)
        self._post = post or self._http

    def _http(self, body: dict, timeout: float):
        h = {"content-type": "application/json", "accept": "application/json, text/event-stream",
             "mcp-protocol-version": PROTOCOL, **self.headers}
        if self.session_id:
            h["mcp-session-id"] = self.session_id
        r = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST", headers=h)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                sid = resp.headers.get("mcp-session-id")
                return resp.status, resp.headers.get("content-type", ""), resp.read().decode("utf-8", "replace"), sid
        except urllib.error.HTTPError as e:
            return e.code, "", e.read().decode("utf-8", "replace"), None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise McpError(f"could not reach {self.url}: {e}") from e

    def request(self, method, params=None, timeout=30):
        i = next(self._ids)
        status, ctype, text, sid = self._post({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}, timeout)
        if sid:
            self.session_id = sid
        if status >= 400:
            raise McpError(f"HTTP {status}: {text[:200]}")
        msgs = []
        if "text/event-stream" in ctype:
            for line in text.splitlines():
                if line.startswith("data:"):
                    try:
                        msgs.append(json.loads(line[5:].strip()))
                    except ValueError:
                        pass
        else:
            try:
                d = json.loads(text)
                msgs = d if isinstance(d, list) else [d]
            except ValueError:
                raise McpError("server sent something that isn't JSON") from None
        for m in msgs:
            if isinstance(m, dict) and m.get("id") == i:
                if "error" in m:
                    raise McpError(str((m["error"] or {}).get("message")))
                return m.get("result") or {}
        raise McpError(f"no answer to {method}")

    def notify(self, method, params=None):
        try:
            self._post({"jsonrpc": "2.0", "method": method, "params": params or {}}, 15)
        except McpError:
            pass

    def close(self):
        pass


# ---------------------------------------------------------------------- servers and hub

@dataclass
class McpServer:
    name: str
    config: dict
    session: _Session | None = None
    tools: list[McpTool] = field(default_factory=list)
    error: str = ""

    def start(self, factory: Callable[[dict], _Session] | None = None) -> None:
        c = self.config
        if factory:
            self.session = factory(c)
        elif c.get("url"):
            self.session = HttpSession(str(c["url"]), c.get("headers") or {})
        elif c.get("command"):
            self.session = StdioSession(str(c["command"]), list(c.get("args") or []), c.get("env") or {}, c.get("cwd"))
        else:
            raise McpError("needs \"command\" or \"url\"")
        self.session.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                            "clientInfo": CLIENT_INFO}, timeout=float(c.get("startup_timeout", 60)))
        self.session.notify("notifications/initialized")
        tools, cursor = [], None
        for _ in range(10):
            res = self.session.request("tools/list", {"cursor": cursor} if cursor else {})
            for t in res.get("tools") or []:
                ann = t.get("annotations") or {}
                tools.append(McpTool(self.name, str(t.get("name", "")), str(t.get("description") or "")[:600],
                                     clean_schema(t.get("inputSchema")), bool(ann.get("readOnlyHint")),
                                     model_name(self.name, str(t.get("name", "")))))
            cursor = res.get("nextCursor")
            if not cursor:
                break
        self.tools = [t for t in tools if t.name]

    def call(self, tool: str, args: dict, timeout: float = 120) -> dict:
        if not self.session:
            raise McpError("server not started")
        return self.session.request("tools/call", {"name": tool, "arguments": args}, timeout=timeout)

    def stop(self) -> None:
        if self.session:
            self.session.close()
            self.session = None


def load_config(path: Path) -> dict:
    try:
        d = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise McpError(f"{path.name} isn't valid JSON: {e}") from e
    servers = d.get("mcpServers", d.get("servers", {})) if isinstance(d, dict) else {}
    return {str(k): v for k, v in servers.items() if isinstance(v, dict) and not v.get("disabled")}


TEMPLATE = {"mcpServers": {
    "files": {"command": "npx",
              "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:\\Users\\YOU\\Documents"],
              "disabled": True}}}


MCP_PRESETS = {
    "files": {"label": "Files (a folder you pick)", "needs_folder": True,
              "entry": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem"]}},
    "memory": {"label": "Memory (notes graph)",
               "entry": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"]}},
    "browser": {"label": "Browser (Playwright)",
                "entry": {"command": "npx", "args": ["-y", "@playwright/mcp@latest"]}},
    # 1.0: Google's own Workspace server (gemini-cli-extensions/workspace, Apache-2.0). He clones and builds it
    # himself (git clone + npm install), then picks that folder; Google's sign-in opens in his browser.
    "workspace": {"label": "Google Workspace: Gmail, Drive, Docs (folder you set up)", "needs_folder": True, "folder_is_cwd": True,
                  "folder_prompt": "Google Workspace server ka folder chuno (jahan git clone + npm install kiya)",
                  "entry": {"command": "node", "args": ["scripts\\start.js"], "startup_timeout": 180}},
}


def add_preset(path: Path, key: str, folder: str = "") -> str:
    """Adds a preset server to mcp.json (keeps the others). Returns the server name it used."""
    p = MCP_PRESETS[key]
    try:
        d = json.loads(path.read_text("utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    servers = d.setdefault("mcpServers", {})
    entry = json.loads(json.dumps(p["entry"]))
    if p.get("needs_folder"):
        if not folder:
            raise ValueError("pick a folder")
        if p.get("folder_is_cwd"):
            entry["cwd"] = folder
        else:
            entry["args"].append(folder)
    if isinstance(servers.get(key), dict) and servers[key].get("disabled"):
        del servers[key]  # the disabled example from the template
    name, n = key, 2
    while name in servers and servers[name] != entry:
        name, n = f"{key}{n}", n + 1
    servers[name] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(d, indent=2), "utf-8")
    return name


def node_version() -> str:
    """'v22.11.0', or '' when Node.js isn't installed."""
    exe = shutil.which("node")
    if not exe:
        return ""
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10,
                           creationflags=0x08000000 if sys.platform == "win32" else 0)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def write_template(path: Path) -> bool:
    """Creates mcp.json with one disabled example server, only if it doesn't exist yet."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(TEMPLATE, indent=2), "utf-8")
    return True


class McpHub:
    def __init__(self, config_path: Path, log: Callable[[str, str], None] = lambda k, t: None,
                 factory: Callable[[dict], _Session] | None = None):
        self.path, self.log, self.factory = config_path, log, factory
        self.servers: dict[str, McpServer] = {}
        self._by_model: dict[str, McpTool] = {}
        self._lock = threading.Lock()
        self.started = False
        self.findings: list = []

    def start(self) -> None:
        """Starts every enabled server (call from a background thread). Errors are logged, not raised."""
        with self._lock:
            self.stop()
            try:
                cfg = load_config(self.path)
            except McpError as e:
                self.log("error", f"MCP: {e}")
                cfg = {}
            for name, c in cfg.items():
                srv = McpServer(name, c)
                try:
                    srv.start(self.factory)
                except Exception as e:  # one bad server must not stop the others
                    srv.error = str(e) or type(e).__name__
                    srv.tools = []
                    srv.stop()
                    self.log("error", f"MCP server '{name}' nahi chala: {e}")
                self.servers[name] = srv
            self._by_model = {}
            from . import mcpscan  # 1.0: check every tool before Friday may use it
            self.findings = mcpscan.scan([t for srv in self.servers.values() for t in srv.tools])
            off = mcpscan.blocked(self.findings)
            for f in self.findings:
                self.log("error" if f.level == "high" else "system", "MCP check: " + f.line())
            for srv in self.servers.values():
                for t in srv.tools:
                    if (t.server, t.name) in off:
                        continue
                    if len(self._by_model) < MAX_TOOLS:
                        self._by_model[t.model_name] = t
            self.started = True
            ok = [f"{n} ({len(s.tools)} tools)" for n, s in self.servers.items() if s.session]
            if ok:
                self.log("system", "MCP ready: " + ", ".join(ok))

    def stop(self) -> None:
        for s in self.servers.values():
            s.stop()
        self.servers = {}
        self._by_model = {}

    def tool_defs(self) -> list[dict]:
        out = []
        for t in self._by_model.values():
            desc = f"[MCP server {t.server}{', read-only' if t.read_only else ''}] {t.description or t.name}"
            out.append({"name": t.model_name, "description": desc[:900], "input_schema": t.schema})
        return out

    def get(self, model_tool: str) -> McpTool | None:
        return self._by_model.get(model_tool)

    def call(self, model_tool: str, args: dict) -> tuple[str, bool]:
        t = self._by_model.get(model_tool)
        if t is None:
            return f"Unknown MCP tool {model_tool}.", True
        srv = self.servers.get(t.server)
        if srv is None or srv.session is None:
            return f"MCP server {t.server} is not running.", True
        try:
            res = srv.call(t.name, args if isinstance(args, dict) else {})
        except McpError as e:
            return f"MCP error from {t.server}: {e}", True
        return result_text(res), bool(res.get("isError"))
