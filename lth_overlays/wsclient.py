"""Mažas WebSocket klientas (RFC 6455) tik su stdlib: socket + ssl.

Naudojamas Streamlabs Socket API (socket.io per websocket) ir OBS websocket v5 ryšiams.
Klientas siunčia maskuotus kadrus, priima suskaidytus pranešimus, pats atsako į ping.
recv() su timeout nepraranda pusiau gauto kadro: baitai lieka buferyje.
"""
from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct
import threading
import time
from urllib.parse import urlparse

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
MAX_MESSAGE = 16 * 1024 * 1024


class WsError(Exception):
    pass


class WsHandshakeError(WsError):
    def __init__(self, status: int, text: str = ""):
        super().__init__(f"HTTP {status}" + (f" {text}" if text else ""))
        self.status = status


class WsClosed(WsError):
    def __init__(self, code: int | None = None, reason: str = ""):
        super().__init__(f"closed {code or ''} {reason}".strip())
        self.code = code
        self.reason = reason


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()


def encode_frame(opcode: int, payload: bytes, mask: bool = True, fin: bool = True) -> bytes:
    head = bytearray([(0x80 if fin else 0) | opcode])
    n = len(payload)
    mbit = 0x80 if mask else 0
    if n < 126:
        head.append(mbit | n)
    elif n < 65536:
        head.append(mbit | 126)
        head += struct.pack("!H", n)
    else:
        head.append(mbit | 127)
        head += struct.pack("!Q", n)
    if not mask:
        return bytes(head) + payload
    key = os.urandom(4)
    return bytes(head) + key + _xor(payload, key)


def _xor(data: bytes, key: bytes) -> bytes:
    if not data:
        return b""
    k = (key * (len(data) // 4 + 1))[:len(data)]
    return (int.from_bytes(data, "big") ^ int.from_bytes(k, "big")).to_bytes(len(data), "big")


def parse_frame(buf: bytearray, limit: int = MAX_MESSAGE):
    """-> (fin, opcode, payload, used) arba None, jei kadras dar nepilnas."""
    if len(buf) < 2:
        return None
    b0, b1 = buf[0], buf[1]
    n = b1 & 0x7F
    i = 2
    if n == 126:
        if len(buf) < 4:
            return None
        n = struct.unpack("!H", bytes(buf[2:4]))[0]
        i = 4
    elif n == 127:
        if len(buf) < 10:
            return None
        n = struct.unpack("!Q", bytes(buf[2:10]))[0]
        i = 10
    if n > limit:
        raise WsError("frame too large")
    key = None
    if b1 & 0x80:
        if len(buf) < i + 4:
            return None
        key = bytes(buf[i:i + 4])
        i += 4
    if len(buf) < i + n:
        return None
    payload = bytes(buf[i:i + n])
    if key:
        payload = _xor(payload, key)
    return bool(b0 & 0x80), b0 & 0x0F, payload, i + n


class WebSocket:
    """Vienas ryšys. send_* galima kviesti iš kelių gijų, recv - tik iš vienos."""

    max_message = MAX_MESSAGE  # galima sumažinti konkrečiam ryšiui (teamlink)

    def __init__(self, url: str, timeout: float = 10.0, headers: dict | None = None):
        u = urlparse(url)
        if u.scheme not in ("ws", "wss"):
            raise WsError(f"bad scheme {u.scheme!r}")
        self.url = url
        host = u.hostname or ""
        port = u.port or (443 if u.scheme == "wss" else 80)
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        raw = socket.create_connection((host, port), timeout=timeout)
        try:
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if u.scheme == "wss":
                ctx = ssl.create_default_context()
                raw = ctx.wrap_socket(raw, server_hostname=host)
            self.sock = raw
            self._buf = bytearray()
            self._send_lock = threading.Lock()
            self._frags = []
            self._frag_op = None
            self.closed = False
            self._handshake(host, port, u.scheme, path, headers or {})
        except BaseException:
            raw.close()
            raise

    # ---- ryšio pradžia ----
    def _handshake(self, host, port, scheme, path, headers):
        key = base64.b64encode(os.urandom(16)).decode()
        default_port = 443 if scheme == "wss" else 80
        hh = host if port == default_port else f"{host}:{port}"
        lines = [f"GET {path} HTTP/1.1", f"Host: {hh}", "Upgrade: websocket", "Connection: Upgrade",
                 f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13", "User-Agent: LTH-Overlays"]
        lines += [f"{k}: {v}" for k, v in headers.items()]
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        while b"\r\n\r\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WsError("connection closed during handshake")
            self._buf += chunk
            if len(self._buf) > 65536:
                raise WsError("handshake too long")
        head, _, rest = bytes(self._buf).partition(b"\r\n\r\n")
        self._buf = bytearray(rest)
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ", 2)
        try:
            status = int(parts[1])
        except (IndexError, ValueError):
            raise WsError("bad handshake response") from None
        if status != 101:
            raise WsHandshakeError(status, parts[2] if len(parts) > 2 else "")
        hdrs = {}
        for ln in lines[1:]:
            k, _, v = ln.partition(":")
            hdrs[k.strip().lower()] = v.strip()
        if hdrs.get("sec-websocket-accept") != accept_key(key):
            raise WsError("bad Sec-WebSocket-Accept")

    # ---- siuntimas ----
    def _send(self, opcode, payload: bytes):
        if self.closed:
            raise WsClosed()
        data = encode_frame(opcode, payload)
        with self._send_lock:
            self.sock.sendall(data)

    def send_text(self, text: str):
        self._send(OP_TEXT, text.encode("utf-8"))

    def send_binary(self, data: bytes):
        self._send(OP_BINARY, data)

    def ping(self, data: bytes = b""):
        self._send(OP_PING, data)

    # ---- gavimas ----
    def settimeout(self, t):
        self.sock.settimeout(t)

    def recv(self, timeout: float | None = None):
        """Kitas pranešimas: str (tekstas) arba bytes. TimeoutError, jei per timeout nieko; WsClosed - uždaryta."""
        if timeout is not None:
            self.sock.settimeout(timeout)
        while True:
            fr = parse_frame(self._buf, self.max_message)
            if fr is None:
                if self.closed:
                    raise WsClosed()
                try:
                    chunk = self.sock.recv(65536)
                except socket.timeout:
                    raise TimeoutError() from None
                except ssl.SSLWantReadError:
                    raise TimeoutError() from None
                if not chunk:
                    self.closed = True
                    raise WsClosed(1006, "eof")
                self._buf += chunk
                continue
            fin, op, payload, used = fr
            del self._buf[:used]
            if op == OP_PING:
                try:
                    self._send(OP_PONG, payload)
                except OSError:
                    pass
                continue
            if op == OP_PONG:
                continue
            if op == OP_CLOSE:
                code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else None
                reason = payload[2:].decode("utf-8", "replace")
                try:
                    self._send(OP_CLOSE, payload[:2])
                except OSError:
                    pass
                self.closed = True
                raise WsClosed(code, reason)
            if op in (OP_TEXT, OP_BINARY):
                if fin:
                    return payload.decode("utf-8", "replace") if op == OP_TEXT else payload
                self._frag_op, self._frags = op, [payload]
                continue
            if op == OP_CONT:
                self._frags.append(payload)
                if sum(len(f) for f in self._frags) > self.max_message:
                    raise WsError("message too large")
                if fin:
                    data = b"".join(self._frags)
                    op0, self._frags, self._frag_op = self._frag_op, [], None
                    return data.decode("utf-8", "replace") if op0 == OP_TEXT else data
                continue
            raise WsError(f"bad opcode {op}")

    def close(self, code: int = 1000, linger: float = 0.0):
        """linger - tiek s laukiama, kol serveris viską perskaitys ir pats užsidarys. Uždarius su neperskaitytais
        duomenimis ryšys nutraukiamas (RST), o Windows tada išmeta ir tai, ką ką tik išsiuntėm."""
        if not self.closed:
            try:
                self._send(OP_CLOSE, struct.pack("!H", code))
                if linger > 0:
                    self.sock.shutdown(socket.SHUT_WR)
                    end = time.monotonic() + linger
                    while (left := end - time.monotonic()) > 0:
                        self.sock.settimeout(left)
                        if not self.sock.recv(65536):
                            break
            except OSError:
                pass
        self.closed = True
        try:
            self.sock.close()
        except OSError:
            pass


def connect(url: str, timeout: float = 10.0, headers: dict | None = None) -> WebSocket:
    return WebSocket(url, timeout, headers)
