"""A small WebSocket client (RFC 6455) on the standard library, for the Gemini Live API.
No extra package, so app-only updates still work on the bundled Python.

Client frames are masked; incoming text/binary frames (also fragmented) are reassembled; ping is
answered with pong; close is answered and ends the stream. HTTPS_PROXY (CONNECT) is honoured."""
from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct
import threading
import urllib.parse

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
MAX_MESSAGE = 32 * 1024 * 1024


class WsError(Exception):
    pass


class WsClosed(WsError):
    def __init__(self, code: int, reason: str):
        super().__init__(f"closed {code}: {reason}")
        self.code, self.reason = code, reason


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()


def encode_frame(opcode: int, payload: bytes, mask: bytes | None = None, fin: bool = True) -> bytes:
    mask = mask if mask is not None else os.urandom(4)
    n = len(payload)
    head = bytes([(0x80 if fin else 0) | opcode])
    if n < 126:
        head += bytes([0x80 | n])
    elif n < 65536:
        head += bytes([0x80 | 126]) + struct.pack(">H", n)
    else:
        head += bytes([0x80 | 127]) + struct.pack(">Q", n)
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def _mask_fast(payload: bytes, mask: bytes) -> bytes:
    if not payload:
        return b""
    m = int.from_bytes((mask * (len(payload) // 4 + 1))[:len(payload)], "big")
    return (int.from_bytes(payload, "big") ^ m).to_bytes(len(payload), "big")


def frame(opcode: int, payload: bytes, mask: bytes | None = None) -> bytes:
    """Same as encode_frame, but fast for big audio chunks."""
    mask = mask if mask is not None else os.urandom(4)
    n = len(payload)
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([0x80 | n])
    elif n < 65536:
        head += bytes([0x80 | 126]) + struct.pack(">H", n)
    else:
        head += bytes([0x80 | 127]) + struct.pack(">Q", n)
    return head + mask + _mask_fast(payload, mask)


class WebSocket:
    def __init__(self, sock):
        self.sock = sock
        self._send_lock = threading.Lock()
        self._buf = b""
        self.closed = False

    # ---- connect
    @classmethod
    def connect(cls, url: str, timeout: float = 15.0, headers: dict | None = None) -> "WebSocket":
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("wss", "ws"):
            raise WsError("only ws:// and wss:// URLs")
        host, port = u.hostname or "", u.port or (443 if u.scheme == "wss" else 80)
        raw = _open_socket(host, port, timeout, use_proxy=(u.scheme == "wss"))
        sock = raw
        if u.scheme == "wss":
            ctx = ssl.create_default_context()
            sock = ctx.wrap_socket(raw, server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        lines = [f"GET {path} HTTP/1.1", f"Host: {host}" + (f":{port}" if u.port else ""), "Upgrade: websocket",
                 "Connection: Upgrade", f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13",
                 "User-Agent: WindowsAgent"]
        lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        ws = cls(sock)
        head = ws._read_until(b"\r\n\r\n", 65536)
        status_line, *hdrs = head.decode("latin-1").split("\r\n")
        parts = status_line.split(" ", 2)
        if len(parts) < 2 or parts[1] != "101":
            body = ws._buf[:300].decode("utf-8", "replace")
            sock.close()
            raise WsError(f"handshake refused: {status_line} {body}".strip())
        h = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in hdrs if x)}
        if h.get("sec-websocket-accept") != accept_key(key):
            sock.close()
            raise WsError("handshake: bad Sec-WebSocket-Accept")
        sock.settimeout(None)
        return ws

    # ---- low level
    def _recv_some(self) -> bytes:
        data = self.sock.recv(65536)
        if not data:
            raise WsClosed(1006, "connection lost")
        return data

    def _read_until(self, marker: bytes, limit: int) -> bytes:
        while marker not in self._buf:
            if len(self._buf) > limit:
                raise WsError("handshake too long")
            self._buf += self._recv_some()
        head, _, self._buf = self._buf.partition(marker)
        return head

    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            self._buf += self._recv_some()
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _read_frame(self) -> tuple[bool, int, bytes]:
        b1, b2 = self._read_exact(2)
        fin, op = bool(b1 & 0x80), b1 & 0x0F
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._read_exact(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._read_exact(8))[0]
        if n > MAX_MESSAGE:
            raise WsError("frame too large")
        mask = self._read_exact(4) if b2 & 0x80 else None
        data = self._read_exact(n)
        if mask:
            data = _mask_fast(data, mask)
        return fin, op, data

    # ---- public
    def send_text(self, text: str) -> None:
        self._send(OP_TEXT, text.encode("utf-8"))

    def _send(self, op: int, payload: bytes) -> None:
        if self.closed:
            raise WsClosed(1006, "already closed")
        with self._send_lock:
            try:
                self.sock.sendall(frame(op, payload))
            except OSError as e:
                self.closed = True
                raise WsClosed(1006, str(e)) from e

    def recv(self) -> str | bytes:
        """Next whole message (str for text, bytes for binary). Raises WsClosed at the end."""
        parts, kind = [], None
        while True:
            fin, op, data = self._read_frame()
            if op == OP_PING:
                self._send(OP_PONG, data)
                continue
            if op == OP_PONG:
                continue
            if op == OP_CLOSE:
                code = struct.unpack(">H", data[:2])[0] if len(data) >= 2 else 1005
                reason = data[2:].decode("utf-8", "replace")
                if not self.closed:
                    try:
                        self._send(OP_CLOSE, data[:2])
                    except WsError:
                        pass
                self.closed = True
                raise WsClosed(code, reason)
            if op in (OP_TEXT, OP_BIN):
                kind, parts = op, [data]
            elif op == OP_CONT and kind is not None:
                parts.append(data)
            else:
                raise WsError(f"unexpected opcode {op}")
            if sum(len(p) for p in parts) > MAX_MESSAGE:
                raise WsError("message too large")
            if fin:
                msg = b"".join(parts)
                return msg.decode("utf-8") if kind == OP_TEXT else msg

    def close(self, code: int = 1000, reason: str = "") -> None:
        if not self.closed:
            try:
                self._send(OP_CLOSE, struct.pack(">H", code) + reason.encode()[:120])
            except WsError:
                pass
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def _open_socket(host: str, port: int, timeout: float, use_proxy: bool):
    proxy = (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or "") if use_proxy else ""
    no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    if proxy and not any(host.endswith(x.strip().lstrip(".")) for x in no_proxy.split(",") if x.strip()):
        p = urllib.parse.urlsplit(proxy if "://" in proxy else "http://" + proxy)
        s = socket.create_connection((p.hostname, p.port or 80), timeout)
        auth = ""
        if p.username:
            tok = base64.b64encode(f"{urllib.parse.unquote(p.username)}:{urllib.parse.unquote(p.password or '')}".encode()).decode()
            auth = f"Proxy-Authorization: Basic {tok}\r\n"
        s.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n{auth}\r\n".encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        if b" 200" not in buf.split(b"\r\n", 1)[0]:
            s.close()
            raise WsError("proxy refused the connection")
        return s
    return socket.create_connection((host, port), timeout)
