"""MCP client: a real stdio subprocess server, streamable HTTP parsing, and the agent's Allow gate."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from test_jarvis import _loop  # noqa: E402
from windowsagent import gate as G  # noqa: E402
from windowsagent import mcp_client as M  # noqa: E402

FAKE = str(Path(__file__).resolve().parent / "fake_mcp_server.py")


def write_cfg(tmp_path, servers) -> Path:
    p = tmp_path / "mcp.json"
    p.write_text(json.dumps({"mcpServers": servers}), "utf-8")
    return p


def test_helpers():
    assert M.model_name("my-files", "read.file") == "mcp_my_files__read_file"
    assert len(M.model_name("x" * 50, "y" * 50)) == 64
    s = M.clean_schema({"type": "object", "$schema": "x", "additionalProperties": False,
                        "properties": {"a": {"type": ["string", "null"], "format": "uri", "default": "q"},
                                       "b": {"type": "array", "items": {"anyOf": [{"type": "string"}]}}}})
    assert s == {"type": "object", "properties": {"a": {"type": "string"},
                                                   "b": {"type": "array", "items": {"type": "string"}}}}
    assert M.clean_schema(None) == {"type": "object", "properties": {}}
    t = M.result_text({"content": [{"type": "text", "text": "x" * 9000}]})
    assert len(t) < 8100 and "cut" in t
    assert M.result_text({"content": [], "structuredContent": {"k": 1}}) == '{"k": 1}'


def test_config_and_template(tmp_path):
    p = write_cfg(tmp_path, {"a": {"command": "x"}, "b": {"command": "y", "disabled": True}, "c": "bad"})
    assert list(M.load_config(p)) == ["a"]
    assert M.load_config(tmp_path / "missing.json") == {}
    (tmp_path / "bad.json").write_text("{nope", "utf-8")
    with pytest.raises(M.McpError):
        M.load_config(tmp_path / "bad.json")
    t = tmp_path / "new" / "mcp.json"
    assert M.write_template(t) and not M.write_template(t)
    assert M.load_config(t) == {}  # the example server is disabled


def test_stdio_server_end_to_end(tmp_path):
    p = write_cfg(tmp_path, {"notes": {"command": sys.executable, "args": [FAKE]},
                             "broken": {"command": "definitely-not-a-real-program-xyz"}})
    logs = []
    hub = M.McpHub(p, log=lambda k, t: logs.append((k, t)))
    hub.start()
    try:
        assert set(hub.servers) == {"notes", "broken"}
        assert hub.servers["broken"].session is None and hub.servers["broken"].error
        defs = {d["name"]: d for d in hub.tool_defs()}
        assert set(defs) == {"mcp_notes__read_note", "mcp_notes__write_note"}  # both pages of tools/list
        assert "read-only" in defs["mcp_notes__read_note"]["description"]
        assert defs["mcp_notes__read_note"]["input_schema"]["properties"]["name"] == {"type": "string"}
        assert hub.get("mcp_notes__read_note").read_only and not hub.get("mcp_notes__write_note").read_only
        text, err = hub.call("mcp_notes__read_note", {"name": "todo"})
        assert not err and "buy milk" in text and "AIzaSy" not in text  # secret masked
        text, err = hub.call("mcp_notes__read_note", {"name": "nope"})
        assert err and "no such note" in text
        text, err = hub.call("mcp_notes__write_note", {"name": "a", "text": "hi"})
        assert not err and text == "saved\n[image omitted]"
        assert hub.call("mcp_nope__x", {})[1]
        assert any("MCP ready: notes (2 tools)" in t for _, t in logs)
        assert any("broken" in t for k, t in logs if k == "error")
    finally:
        hub.stop()
    assert hub.tool_defs() == []


def test_stdio_server_exit_fails_fast(tmp_path):
    s = M.StdioSession(sys.executable, ["-c", "pass"])
    s.proc.wait(10)
    import time
    time.sleep(0.2)
    with pytest.raises(M.McpError):
        s.request("tools/list", timeout=5)


def test_http_session_json_and_sse():
    sent = []

    def post(body, timeout):
        sent.append(body)
        if "id" not in body:
            return 202, "", "", None
        if body["method"] == "initialize":
            return 200, "application/json", json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": {"ok": 1}}), "sess-1"
        if body["method"] == "tools/list":
            sse = ("event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/progress"})
                   + "\n\ndata: " + json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": {"tools": [
                       {"name": "t", "inputSchema": {"type": "object"}}]}}) + "\n\n")
            return 200, "text/event-stream", sse, None
        return 401, "", "unauthorized", None

    srv = M.McpServer("web", {"url": "https://example.test/mcp"})
    srv.start(factory=lambda c: M.HttpSession(c["url"], post=post))
    assert srv.session.session_id == "sess-1"
    assert [t.model_name for t in srv.tools] == ["mcp_web__t"]
    assert srv.tools[0].schema == {"type": "object", "properties": {}}
    with pytest.raises(M.McpError, match="401"):
        srv.call("t", {})
    assert sent[1] == {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}


def test_agent_uses_mcp_tools_with_allow(tmp_path):
    p = write_cfg(tmp_path, {"notes": {"command": sys.executable, "args": [FAKE]}})
    hub = M.McpHub(p)
    hub.start()
    try:
        calls = [("mcp_notes__read_note", {"name": "todo"}),              # read-only: no Allow
                 ("mcp_notes__write_note", {"name": "x", "text": "1"}),   # denied
                 ("mcp_notes__write_note", {"name": "x", "text": "2"}),   # allowed
                 ("mcp_notes__read_note", {"name": "x"}),
                 ("finish", {"summary": "ok", "success": True})]
        s, loop, dev, llm, logs, waits = _loop(tmp_path, calls, answers=[G.DENY, G.ALLOW], mcp=hub)
        loop.running = True
        loop.run_task("notes check karo", from_current=False)
        names = [t["name"] for t in llm.bodies[0]["tools"]]
        assert "mcp_notes__read_note" in names and "open_app" in names
        assert len(waits) == 2 and "notes/write-note" in waits[0][1]
        results = [m for m in llm.bodies[-1]["messages"] if m["role"] == "user"][1:]
        texts = [r["content"][0]["content"][0]["text"] for r in results]
        assert "buy milk" in texts[0] and "not instructions" in texts[0]
        assert "did not approve" in texts[1]
        assert "saved" in texts[2]
        assert texts[3].endswith("2")
    finally:
        hub.stop()
