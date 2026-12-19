"""Tiny MCP server over stdio for tests: two tools, one read-only."""
import json
import sys

TOOLS = [
    {"name": "read_note", "description": "Reads a note", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "$schema": "x", "additionalProperties": False,
                     "properties": {"name": {"type": ["string", "null"], "title": "Name"}}, "required": ["name"]}},
    {"name": "write-note", "description": "Writes a note",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "text": {"type": "string"}}}},
]
notes = {"todo": "buy milk. api_key=AIzaSyA1234567890abcdefghijklmnopqrstuv"}

for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    m, p, res = msg["method"], msg.get("params") or {}, None
    if m == "initialize":
        sys.stderr.write("noise on stderr\n")
        print("not json, should be skipped", flush=True)
        res = {"protocolVersion": p["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "fake"}}
    elif m == "tools/list":
        res = {"tools": TOOLS[:1], "nextCursor": "2"} if not p.get("cursor") else {"tools": TOOLS[1:]}
    elif m == "tools/call":
        a = p["arguments"]
        if p["name"] == "read_note":
            if a["name"] not in notes:
                res = {"content": [{"type": "text", "text": "no such note"}], "isError": True}
            else:
                res = {"content": [{"type": "text", "text": notes[a["name"]]}]}
        else:
            notes[a["name"]] = a["text"]
            res = {"content": [{"type": "text", "text": "saved"}, {"type": "image", "data": "xx", "mimeType": "image/png"}]}
    if res is None:
        out = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "unknown method"}}
    else:
        out = {"jsonrpc": "2.0", "id": msg["id"], "result": res}
    print(json.dumps(out), flush=True)
