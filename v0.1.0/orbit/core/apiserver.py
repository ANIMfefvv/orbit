"""本机控制接口（为手机伴侣端预留）：127.0.0.1:38458，Bearer Token 鉴权，HTTP + WebSocket 事件推送。

接口清单：
  GET  /status        引擎状态、当前模式、线路、用量
  POST /start         启动加速（可选 body {"mode": "hosts"}）
  POST /stop          停止加速
  GET  /lines         线路列表与测速结果
  GET  /achievements  成就与徽章（由成就模块提供）
  GET  /pet           桌宠状态（由桌宠模块提供）
  WS   /events        WebSocket，实时推送引擎事件
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
from urllib.parse import parse_qs, urlsplit

from . import config, logfile
from .tlsio import Buffered

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Authorization, Content-Type, X-Orbit-Token",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
}


def _hdr(headers, name: str) -> str:
    lname = name.lower()
    for k, v in headers:
        if k.lower() == lname:
            return v
    return ""


def _parse_req(head: bytes):
    text = head.decode("latin-1")
    lines = text.split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) < 2:
        raise ValueError("bad request")
    method, target = parts[0].upper(), parts[1]
    version = parts[2] if len(parts) > 2 else "HTTP/1.1"
    headers = []
    for ln in lines[1:]:
        if not ln:
            continue
        if ":" in ln:
            k, v = ln.split(":", 1)
            headers.append((k.strip(), v.strip()))
    return method, target, version, headers


def _http_response(status: int, body: bytes, content_type: str = "application/json; charset=utf-8", extra: dict | None = None) -> bytes:
    reasons = {200: "OK", 202: "Accepted", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found", 405: "Method Not Allowed", 500: "Internal Server Error"}
    headers = {
        "Content-Type": content_type,
        "Content-Length": str(len(body)),
        "Connection": "close",
        "Cache-Control": "no-store",
        **CORS,
    }
    if extra:
        headers.update(extra)
    head = f"HTTP/1.1 {status} {reasons.get(status, 'OK')}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n"
    return head.encode("latin-1") + body


def _json(status: int, obj) -> bytes:
    return _http_response(status, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))


def _ws_frame(payload: bytes, opcode: int = 0x1) -> bytes:
    head = bytearray([0x80 | (opcode & 0x0F)])
    n = len(payload)
    if n < 126:
        head.append(n)
    elif n < 65536:
        head.append(126)
        head += struct.pack("!H", n)
    else:
        head.append(127)
        head += struct.pack("!Q", n)
    return bytes(head) + payload


def _queue_put(q: asyncio.Queue, item) -> None:
    try:
        q.put_nowait(item)
    except asyncio.QueueFull:
        pass


class ApiServer:
    def __init__(self, engine):
        self.engine = engine
        self._server: asyncio.AbstractServer | None = None
        self.port = int(engine.settings.get("api_port", config.API_PORT_BASE) or config.API_PORT_BASE)
        self.running = False

    def info(self) -> dict:
        token = str(self.engine.settings.get("api_token") or "")
        return {
            "enabled": bool(self.engine.settings.get("api_enabled", True)),
            "running": self.running,
            "host": config.BIND_HOST,
            "port": self.port,
            "base": f"http://{config.BIND_HOST}:{self.port}",
            "token": token,
            "endpoints": ["GET /status", "POST /start", "POST /stop", "GET /lines", "GET /achievements", "GET /pet", "WS /events"],
        }

    async def start(self, host: str = config.BIND_HOST, port: int | None = None) -> bool:
        if self.running:
            return True
        self.port = int(port or self.engine.settings.get("api_port", config.API_PORT_BASE) or config.API_PORT_BASE)
        try:
            self._server = await asyncio.start_server(self._handle, host, self.port, reuse_address=True, limit=65536)
            self.running = True
            logfile.info(f"本机控制接口已启动：http://{host}:{self.port}", "API")
            return True
        except OSError as exc:
            logfile.warn(f"本机控制接口启动失败（端口 {self.port}）：{exc}", "API")
            self.running = False
            return False

    async def stop(self) -> None:
        self.running = False
        if self._server is not None:
            try:
                self._server.close()
                await self._server.wait_closed()
            except Exception:
                pass
            self._server = None

    # ══════════════ 鉴权 ══════════════
    def _authorized(self, headers, query: dict) -> bool:
        token = str(self.engine.settings.get("api_token") or "")
        if not token:
            return False
        auth = _hdr(headers, "authorization").strip()
        if auth.lower().startswith("bearer ") and auth[7:].strip() == token:
            return True
        if _hdr(headers, "x-orbit-token").strip() == token:
            return True
        return (query.get("token") or [""])[0] == token

    # ══════════════ 数据 ══════════════
    def _status(self) -> dict:
        snap = self.engine.snapshot()
        return {
            "version": config.VERSION,
            "app": config.APP_NAME,
            "state": snap["state"],
            "mode": snap["mode"],
            "mode_label": snap["mode_label"],
            "uptime": snap["uptime"],
            "active_line": snap["active_line"],
            "active_ms": snap["active_ms"],
            "usage": snap["usage"],
            "lines_last_refresh": snap["lines_last_refresh"],
            "error": snap["error"],
        }

    def _lines(self) -> dict:
        snap = self.engine.snapshot()
        return {"state": snap["state"], "active_line": snap["active_line"], "lines": snap["lines"], "last_refresh": snap["lines_last_refresh"]}

    def _extra(self, name: str, fallback: dict) -> dict:
        providers = getattr(self.engine, "extra_providers", None) or {}
        fn = providers.get(name)
        if fn is None:
            return fallback
        try:
            return dict(fn())
        except Exception as exc:
            return {"error": str(exc)}

    # ══════════════ HTTP 处理 ══════════════
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            buffered = Buffered(_ReaderWrap(reader))
            try:
                head = await asyncio.wait_for(buffered.read_until(b"\r\n\r\n", config.MAX_HEADER), 15.0)
                method, target, _version, headers = _parse_req(head)
            except Exception:
                return
            parts = urlsplit(target)
            path = parts.path.rstrip("/") or "/"
            query = parse_qs(parts.query)
            body = b""
            cl = _hdr(headers, "content-length").strip()
            if cl.isdigit() and int(cl) > 0:
                body = await asyncio.wait_for(buffered.read_exact(min(int(cl), 65536)), 10.0)

            if method == "OPTIONS":
                writer.write(_http_response(200, b"", "text/plain", CORS))
                await writer.drain()
                return

            if not self._authorized(headers, query):
                writer.write(_json(401, {"ok": False, "error": "未授权：请在 Authorization: Bearer <token> 中携带令牌"}))
                await writer.drain()
                return

            # WebSocket
            if path == "/events" and _hdr(headers, "upgrade").lower() == "websocket":
                await self._handle_ws(reader, writer, headers, buffered)
                return

            resp = await self._route(method, path, body)
            writer.write(resp)
            await writer.drain()
        except Exception as exc:
            logfile.debug(f"API 处理出错：{exc}", "API")
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def _route(self, method: str, path: str, body: bytes) -> bytes:
        eng = self.engine
        if path == "/status":
            if method != "GET":
                return _json(405, {"ok": False, "error": "method not allowed"})
            return _json(200, {"ok": True, **self._status()})
        if path == "/lines":
            if method != "GET":
                return _json(405, {"ok": False, "error": "method not allowed"})
            return _json(200, {"ok": True, **self._lines()})
        if path == "/achievements":
            if method != "GET":
                return _json(405, {"ok": False, "error": "method not allowed"})
            return _json(200, {"ok": True, **self._extra("achievements", {"available": False, "items": []})})
        if path == "/pet":
            if method != "GET":
                return _json(405, {"ok": False, "error": "method not allowed"})
            return _json(200, {"ok": True, **self._extra("pet", {"available": False})})
        if path == "/start":
            if method != "POST":
                return _json(405, {"ok": False, "error": "method not allowed"})
            if body:
                try:
                    data = json.loads(body.decode("utf-8", "replace"))
                    if isinstance(data, dict) and data.get("mode"):
                        from .settings import MODES

                        if data["mode"] in MODES:
                            eng.settings["mode"] = data["mode"]
                except Exception:
                    pass
            if eng.state not in ("running", "starting"):
                asyncio.create_task(eng._start())
            return _json(202, {"ok": True, "state": "starting"})
        if path == "/stop":
            if method != "POST":
                return _json(405, {"ok": False, "error": "method not allowed"})
            if eng.state not in ("stopped", "stopping"):
                asyncio.create_task(eng._stop())
            return _json(202, {"ok": True, "state": "stopping"})
        return _json(404, {"ok": False, "error": "not found", "path": path})

    # ══════════════ WebSocket ══════════════
    async def _handle_ws(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, headers, buffered: Buffered) -> None:
        key = _hdr(headers, "sec-websocket-key").strip()
        if not key:
            writer.write(_json(400, {"ok": False, "error": "missing Sec-WebSocket-Key"}))
            await writer.drain()
            return
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
        handshake = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("latin-1")
        writer.write(handshake)
        await writer.drain()

        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=64)

        def push(evt: dict) -> None:
            try:
                payload = json.dumps(evt, ensure_ascii=False, default=str)
            except Exception:
                return
            try:
                loop.call_soon_threadsafe(_queue_put, q, payload)
            except Exception:
                pass

        self.engine.add_listener(push)

        async def sender() -> None:
            hello = json.dumps({"type": "hello", **self._status()}, ensure_ascii=False, default=str)
            writer.write(_ws_frame(hello.encode("utf-8")))
            await writer.drain()
            while True:
                payload = await q.get()
                writer.write(_ws_frame(payload.encode("utf-8")))
                await writer.drain()

        async def receiver() -> None:
            # 从 Buffered 中可能已预读的数据起步
            while True:
                hdr = await buffered.read_exact(2)
                opcode = hdr[0] & 0x0F
                masked = bool(hdr[1] & 0x80)
                ln = hdr[1] & 0x7F
                if ln == 126:
                    ln = struct.unpack("!H", await buffered.read_exact(2))[0]
                elif ln == 127:
                    ln = struct.unpack("!Q", await buffered.read_exact(8))[0]
                mask = await buffered.read_exact(4) if masked else None
                data = await buffered.read_exact(ln) if ln else b""
                if mask and data:
                    data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
                if opcode == 0x8:  # close
                    return
                if opcode == 0x9:  # ping → pong
                    writer.write(_ws_frame(data, opcode=0xA))
                    await writer.drain()
                # 客户端发来的文本/二进制消息忽略（本接口只推送）

        tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
        try:
            done, pend = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pend:
                t.cancel()
            await asyncio.gather(*pend, return_exceptions=True)
        finally:
            self.engine.remove_listener(push)
            try:
                writer.close()
            except Exception:
                pass


class _ReaderWrap:
    def __init__(self, reader):
        self.reader = reader

    async def read(self, n: int = 65536) -> bytes:
        return await self.reader.read(n)