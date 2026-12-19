"""Speech-to-speech: the stdlib WebSocket client against a local server, and the Live session protocol."""
from __future__ import annotations

import base64
import json
import socket
import struct
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from windowsagent import live as L, wsclient as W  # noqa: E402


# ---------------------------------------------------------------------- tiny RFC 6455 test server

def _server_frame(op, payload, fin=True):
    n = len(payload)
    head = bytes([(0x80 if fin else 0) | op])
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack(">H", n)
    else:
        head += bytes([127]) + struct.pack(">Q", n)
    return head + payload


def _read_client_frame(conn, buf):
    def need(k):
        nonlocal buf
        while len(buf) < k:
            d = conn.recv(65536)
            if not d:
                raise EOFError
            buf += d
    need(2)
    b1, b2 = buf[0], buf[1]
    assert b2 & 0x80, "client frames must be masked"
    n, off = b2 & 0x7F, 2
    if n == 126:
        need(4)
        n, off = struct.unpack(">H", buf[2:4])[0], 4
    elif n == 127:
        need(10)
        n, off = struct.unpack(">Q", buf[2:10])[0], 10
    need(off + 4 + n)
    mask = buf[off:off + 4]
    data = bytes(b ^ mask[i % 4] for i, b in enumerate(buf[off + 4:off + 4 + n]))
    return b1 & 0x0F, data, buf[off + 4 + n:]


def serve_once(script):
    """Starts a one-connection server; script(conn, recv) runs after the handshake."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    seen = {}

    def run():
        conn, _ = srv.accept()
        req = b""
        while b"\r\n\r\n" not in req:
            req += conn.recv(4096)
        head = req.decode()
        seen["request"] = head
        key = [ln.split(":", 1)[1].strip() for ln in head.split("\r\n") if ln.lower().startswith("sec-websocket-key")][0]
        if "bad-accept" in head:
            conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                         b"Sec-WebSocket-Accept: wrong\r\n\r\n")
            conn.close()
            return
        if "refuse" in head:
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 6\r\n\r\nno way")
            conn.close()
            return
        conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {W.accept_key(key)}\r\n\r\n").encode())
        state = {"buf": b""}

        def recv():
            op, data, state["buf"] = _read_client_frame(conn, state["buf"])
            return op, data
        try:
            script(conn, recv, seen)
        finally:
            conn.close()
            srv.close()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return port, seen, t


def test_ws_roundtrip_fragments_ping_close():
    def script(conn, recv, seen):
        op, data = recv()
        seen["got"] = (op, data.decode())
        op, data = recv()  # a big message (extended length)
        seen["big"] = len(data)
        conn.sendall(_server_frame(W.OP_PING, b"hi"))
        conn.sendall(_server_frame(W.OP_TEXT, b'{"a":', fin=False) + _server_frame(W.OP_CONT, b' 1}'))
        op, data = recv()
        seen["pong"] = (op, data)
        conn.sendall(_server_frame(W.OP_BIN, bytes(70000)))
        conn.sendall(_server_frame(W.OP_CLOSE, struct.pack(">H", 1007) + b"API key not valid"))
        seen["close_reply"] = recv()

    port, seen, t = serve_once(script)
    ws = W.WebSocket.connect(f"ws://127.0.0.1:{port}/ws/x?key=abc", timeout=5)
    ws.send_text("namaste नमस्ते")
    ws.send_text("x" * 70000)
    assert json.loads(ws.recv()) == {"a": 1}
    assert ws.recv() == bytes(70000)
    with pytest.raises(W.WsClosed) as e:
        ws.recv()
    assert e.value.code == 1007 and "not valid" in e.value.reason
    t.join(5)
    assert seen["got"] == (W.OP_TEXT, "namaste नमस्ते") and seen["big"] == 70000
    assert seen["pong"] == (W.OP_PONG, b"hi")
    assert seen["close_reply"][0] == W.OP_CLOSE
    assert "GET /ws/x?key=abc HTTP/1.1" in seen["request"] and "Sec-WebSocket-Version: 13" in seen["request"]
    with pytest.raises(W.WsClosed):
        ws.send_text("after close")


@pytest.mark.parametrize("path,err", [("/bad-accept", "Accept"), ("/refuse", "403")])
def test_ws_handshake_errors(path, err):
    port, seen, t = serve_once(lambda c, r, s: None)
    with pytest.raises(W.WsError, match=err):
        W.WebSocket.connect(f"ws://127.0.0.1:{port}{path}", timeout=5)


def test_frame_encoding():
    m = b"\x01\x02\x03\x04"
    assert W.frame(W.OP_TEXT, b"abc", m) == W.encode_frame(W.OP_TEXT, b"abc", m)
    assert W.frame(W.OP_BIN, bytes(300), m)[1] == 0x80 | 126
    assert W.accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="  # RFC 6455 example
    with pytest.raises(W.WsError):
        W.WebSocket.connect("https://example.com")


# ---------------------------------------------------------------------- Live session

class FakeWs:
    def __init__(self, script):
        self.sent, self.closed = [], False
        self.script = list(script)  # messages to return from recv, None = block until closed
        self.cv = threading.Condition()

    def send_text(self, t):
        with self.cv:
            self.sent.append(json.loads(t))
            self.cv.notify_all()

    def recv(self):
        with self.cv:
            while True:
                if self.closed:
                    raise W.WsClosed(1000, "")
                if self.script:
                    item = self.script[0]
                    if callable(item):
                        if not item(self.sent):
                            self.cv.wait(0.05)
                            continue
                        self.script.pop(0)
                        continue
                    return json.dumps(self.script.pop(0))
                self.cv.wait(0.05)

    def close(self):
        with self.cv:
            self.closed = True
            self.cv.notify_all()


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class FakeMic:
    def __init__(self, clock, pattern, step=0.1):
        self.clock, self.pattern, self.step = clock, pattern, step

    def chunks(self, stop):
        import time as _t
        loud = struct.pack("<h", 3000) * 1600
        quiet = bytes(3200)
        i = 0
        while not stop.is_set() and i < 2000:
            self.clock.t += self.step
            yield loud if (i < len(self.pattern) and self.pattern[i]) else quiet
            i += 1
            _t.sleep(0.002)


class FakePlayer:
    def __init__(self):
        self.fed, self.flushed = [], 0

    def feed(self, pcm):
        self.fed.append(pcm)

    def busy(self):
        return False

    def flush(self):
        self.flushed += 1


def audio_part(b):
    return {"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": base64.b64encode(b).decode()}}


def test_setup_and_system_text():
    sys_t = L.system_text("Write ask_user questions and the finish summary in short Hinglish.", "Sat 19 Dec 2026, 11:20 PM",
                          notes="- window seat pasand", custom="replies chhote")
    m = L.setup_message("gemini-4-live", "Kore", sys_t)["setup"]
    assert m["model"] == "models/gemini-4-live" and m["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert m["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Kore"
    assert m["tools"][0]["functionDeclarations"][0]["name"] == "run_on_laptop"
    assert m["proactivity"] == {"proactiveAudio": True} and "inputAudioTranscription" in m
    t = m["systemInstruction"]["parts"][0]["text"]
    assert "Speak in short Hinglish" in t and "window seat" in t and "replies chhote" in t and "passwords" in t
    a = json.loads(L.audio_message(b"\x01\x00"))
    assert a["realtimeInput"]["audio"]["mimeType"] == "audio/pcm;rate=16000"


def test_live_session_instant_tool_then_idle():
    clock = Clock()
    tool_calls = []
    script = [
        {"setupComplete": {}},
        lambda sent: sum("realtimeInput" in m for m in sent) >= 5,  # wait for some mic audio
        {"serverContent": {"inputTranscription": {"text": "volume badha "}}},
        {"serverContent": {"inputTranscription": {"text": "do"}}},
        {"toolCall": {"functionCalls": [{"id": "c1", "name": "run_on_laptop", "args": {"request": "volume badha do"}}]}},
        lambda sent: any("toolResponse" in m for m in sent),
        {"serverContent": {"modelTurn": {"parts": [audio_part(b"\x00\x01" * 100)]}}},
        {"serverContent": {"outputTranscription": {"text": "Volume badha diya."}}},
        {"serverContent": {"turnComplete": True}},
    ]
    ws = FakeWs(script)
    users, models = [], []
    player = FakePlayer()

    def tool(req):
        tool_calls.append(req)
        return L.ToolResult("Volume badha diya. card 4111 1111 1111 1111")

    s = L.LiveSession(lambda url: ws, "KEY123", L.setup_message("gemini-4-live", "", "x"), tool,
                      FakeMic(clock, [1] * 10), player, on_user_text=users.append, on_model_text=models.append,
                      idle_s=3, clock=clock)
    why = s.run()
    assert why == "idle"
    assert ws.sent[0]["setup"]["model"] == "models/gemini-4-live"
    assert tool_calls == ["volume badha do"]
    resp = [m for m in ws.sent if "toolResponse" in m][0]["toolResponse"]["functionResponses"][0]
    assert resp["id"] == "c1" and "4111" not in resp["response"]["result"]
    assert users == ["volume badha do"] and models == ["Volume badha diya."]
    assert player.fed and s.stats.first_audio_s and ws.closed


def test_live_session_task_ends_after_turn_and_half_duplex():
    clock = Clock()
    script = [
        {"setupComplete": {}},
        lambda sent: sum("realtimeInput" in m for m in sent) >= 3,
        {"toolCall": {"functionCalls": [{"id": "c2", "name": "run_on_laptop", "args": {"request": "IRCTC pe train dekho"}}]}},
        lambda sent: any("toolResponse" in m for m in sent),
        {"serverContent": {"modelTurn": {"parts": [audio_part(b"\x00\x00" * 10)]}, "interrupted": True}},
        {"serverContent": {"turnComplete": True}},
    ]
    ws = FakeWs(script)

    class BusyPlayer(FakePlayer):
        busy_until = 0

        def busy(self):
            return clock.t < self.busy_until

    player = BusyPlayer()
    s = L.LiveSession(lambda url: ws, "K", {"setup": {}}, lambda r: L.ToolResult("Started", end_session=True),
                      FakeMic(clock, [1] * 3), player, idle_s=30, clock=clock)
    assert s.run() == "task"
    assert player.flushed == 1  # interrupted -> playback queue emptied

    # half duplex: nothing is sent while the reply plays
    clock2 = Clock()
    ws2 = FakeWs([{"setupComplete": {}}])
    p2 = BusyPlayer()
    p2.busy = lambda: True
    s2 = L.LiveSession(lambda url: ws2, "K", {"setup": {}}, lambda r: L.ToolResult(""), FakeMic(clock2, []), p2,
                       idle_s=1, max_s=5, clock=clock2)
    assert s2.run() == "max"
    assert not any("realtimeInput" in m for m in ws2.sent)


def test_live_session_start_errors_hide_key():
    def boom(url):
        raise W.WsError(f"handshake refused: 400 for {url}")
    s = L.LiveSession(boom, "SECRETKEY", {"setup": {}}, lambda r: None, FakeMic(Clock(), []), FakePlayer())
    with pytest.raises(L.LiveError) as e:
        s.run()
    assert "SECRETKEY" not in str(e.value) and "***" in str(e.value)

    ws = FakeWs([{"error": {"message": "model not found"}}])
    s = L.LiveSession(lambda url: ws, "K", {"setup": {}}, lambda r: None, FakeMic(Clock(), []), FakePlayer())
    with pytest.raises(L.LiveError, match="setupComplete"):
        s.run()

    class Closing(FakeWs):
        def recv(self):
            raise W.WsClosed(1007, "API key not valid")
    s = L.LiveSession(lambda url: Closing([]), "K", {"setup": {}}, lambda r: None, FakeMic(Clock(), []), FakePlayer())
    with pytest.raises(L.LiveError, match="key not valid"):
        s.run()


def test_player_busy_timing():
    t = [10.0]
    p = L.Player(open_stream=lambda: type("S", (), {"write": lambda self, b: None, "close": lambda self: None})(),
                 clock=lambda: t[0])
    assert not p.busy()
    p.feed(bytes(48000))  # 1 s of 24 kHz 16-bit audio
    assert p.busy()
    t[0] += 1.2
    assert p.busy()  # echo tail
    t[0] += 0.2
    assert not p.busy()
    p.feed(bytes(48000))
    p.flush()
    assert not p.busy()


# ---------------------------------------------------------------------- 0.5.0 helpers

def test_ui_theme():
    from windowsagent import ui_theme as UT
    light, dark = UT.palette("auto", False), UT.palette("auto", True)
    assert not light["dark"] and dark["dark"] and UT.palette("dark", False)["dark"] and not UT.palette("light", True)["dark"]
    assert UT.chip("listening", light)[0] == "#2563EB" and UT.chip("nope", dark)[1] == "Ready"
    assert UT.voice_state("Sun raha hoon…") == "listening" and UT.voice_state("Bol raha hoon…") == "speaking"
    assert UT.voice_state("Jud raha hoon…") == "thinking" and UT.voice_state("Theek hai") == "ready"
    h = UT.message_html("user", "<script>x</script> dekho https://example.com/a?b=1", light)
    assert "&lt;script&gt;" in h and '<a href="https://example.com/a?b=1">' in h and light["user_bg"] in h
    assert "⚠" in UT.message_html("error", "x", dark) and dark["error_bg"] in UT.message_html("error", "x", dark)
    page = UT.page_html([("system", "hi"), ("agent", "a\nb")], dark)
    assert dark["bg"] in page and "a<br>b" in page


def test_update_url_list(tmp_path):
    from windowsagent import updater
    from windowsagent.config import DEFAULT_UPDATE_URLS, Settings
    s = Settings(tmp_path)
    assert s.update_urls == list(DEFAULT_UPDATE_URLS) and "dev129/WindowsAgent/main/dist" in s.update_urls[0]
    calls = []

    def get(u):
        calls.append(u)
        if "releases" not in u:
            raise OSError("404")
        return {"version": "9.9.9"}
    assert updater.check_any(["https://a/dist", "https://b/releases"], get) == {"version": "9.9.9"}
    with pytest.raises(OSError):
        updater.check_any(["https://a/x"], get)
    assert s.voice_engine == "live" and s.live_model == "gemini-4-live" and s.theme == "auto"
    s.voice_engine, s.theme = "nope", "neon"
    assert s.voice_engine == "live" and s.theme == "auto"


def test_settings_migrate_update_url(tmp_path):
    from windowsagent.config import Settings
    (tmp_path / "settings.json").write_text(json.dumps({"schema": 4, "update_url":
        "https://raw.githubusercontent.com/dev129/WindowsAgent-releases/main/latest.json"}))
    s = Settings(tmp_path)
    s.migrate()
    assert len(s.update_urls) == 2


def test_shortcut_script():
    from windowsagent import shortcuts
    cmd = [r"C:\Users\Dev's PC\WindowsAgent\python\pythonw.exe", r"C:\Users\Dev's PC\WindowsAgent\app\run.pyw"]
    ps = shortcuts.ps_script("'X.lnk'", cmd)
    assert "Dev''s PC" in ps and "IconLocation=" in ps and ',0' in ps and '"C:\\Users\\Dev\'\'s PC\\WindowsAgent\\app\\run.pyw"' in ps
    assert shortcuts.start_menu_dir().parts[-3:] == ("Windows", "Start Menu", "Programs")


def test_ensure_start_menu(tmp_path, monkeypatch):
    from windowsagent import shortcuts
    from windowsagent.config import Settings
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "cfg").mkdir()
    s = Settings(tmp_path / "cfg")
    ran = []

    def run(args, **kw):
        ran.append(args)
        lnk = shortcuts.start_menu_dir() / "WindowsAgent.lnk"
        lnk.write_text("x")
        return type("R", (), {"returncode": 0})()
    cmd = ["C:/py/pythonw.exe", "C:/app/run.pyw"]
    assert "Start menu" in shortcuts.ensure_start_menu(cmd, s, run)
    assert shortcuts.ensure_start_menu(cmd, s, run) is None and len(ran) == 1  # already there
    assert shortcuts.ensure_start_menu(["D:/py/pythonw.exe", "D:/app/run.pyw"], s, run) and len(ran) == 2  # moved


def test_mcp_presets(tmp_path):
    from windowsagent import mcp_client as M
    p = tmp_path / "mcp.json"
    M.write_template(p)
    assert M.add_preset(p, "files", r"C:\Users\me\Documents") == "files"
    assert M.add_preset(p, "memory") == "memory"
    assert M.add_preset(p, "files", r"D:\Work") == "files2"
    assert M.add_preset(p, "memory") == "memory"  # same entry: not duplicated
    cfg = M.load_config(p)
    assert set(cfg) == {"files", "memory", "files2"}
    assert cfg["files"]["args"][-1] == r"C:\Users\me\Documents"
    with pytest.raises(ValueError):
        M.add_preset(p, "files", "")
    assert isinstance(M.node_version(), str)
