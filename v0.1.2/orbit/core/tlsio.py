"""TLS 辅助：ClientHello SNI 解析、MemoryBIO 异步 TLS 流、带缓冲的流读取器、上游连接对象 Conn。"""
from __future__ import annotations

import asyncio
import ssl
import time
from dataclasses import dataclass, field

from . import config


# ────────────────────────────── ClientHello / SNI ──────────────────────────────
def client_hello_sni(data: bytes) -> tuple[bool, bool, str | None]:
    """解析 TLS ClientHello。

    返回 (is_tls, complete, sni)：
      is_tls=False        不是 TLS 记录（可以当明文 HTTP 处理）
      is_tls=True, complete=False  数据还不够，继续读
      is_tls=True, complete=True   解析完成，sni 可为 None（客户端没带 SNI）
    """
    if len(data) < 2:
        return True, False, None
    if data[0] != 0x16 or data[1] != 0x03:
        return False, False, None
    if len(data) < 5:
        return True, False, None
    rec_len = int.from_bytes(data[3:5], "big")
    if len(data) < 5 + rec_len:
        return True, False, None
    body = data[5 : 5 + rec_len]
    try:
        if not body or body[0] != 0x01:  # handshake type = ClientHello
            return True, True, None
        if len(body) < 4:
            return True, False, None
        hs_len = int.from_bytes(body[1:4], "big")
        if len(body) < 4 + hs_len:
            return True, False, None
        p = 4 + 2 + 32  # 跳过 handshake 头 / 版本 / random
        if p >= len(body):
            return True, True, None
        sid_len = body[p]
        p += 1 + sid_len
        cs_len = int.from_bytes(body[p : p + 2], "big")
        p += 2 + cs_len
        comp_len = body[p]
        p += 1 + comp_len
        if p + 2 > len(body):
            return True, True, None
        ext_total = int.from_bytes(body[p : p + 2], "big")
        p += 2
        end = min(len(body), p + ext_total)
        sni: str | None = None
        while p + 4 <= end:
            ext_type = int.from_bytes(body[p : p + 2], "big")
            ext_len = int.from_bytes(body[p + 2 : p + 4], "big")
            p += 4
            if ext_type == 0x0000 and p + 2 <= end:  # server_name
                q = p + 2
                list_end = min(end, p + 2 + int.from_bytes(body[p : p + 2], "big"))
                while q + 3 <= list_end:
                    name_type = body[q]
                    name_len = int.from_bytes(body[q + 1 : q + 3], "big")
                    q += 3
                    if name_type == 0 and q + name_len <= list_end:
                        try:
                            sni = body[q : q + name_len].decode("ascii").lower()
                        except UnicodeDecodeError:
                            sni = None
                        break
                    q += name_len
                if sni:
                    return True, True, sni
            p += ext_len
        return True, True, sni
    except (IndexError, ValueError):
        return True, True, None


# ────────────────────────────── 异步 TLS 流 ──────────────────────────────
class TlsStream:
    """把 asyncio 的 reader/writer 包成 TLS 流（基于 MemoryBIO，服务端/客户端通用）。"""

    def __init__(self, reader, writer, context: ssl.SSLContext, server_side: bool, server_hostname: str | None = None, initial: bytes = b""):
        self.reader = reader
        self.writer = writer
        self.context = context
        self.server_side = server_side
        self.server_hostname = server_hostname
        self._in = ssl.MemoryBIO()
        self._out = ssl.MemoryBIO()
        self.sslobj = context.wrap_bio(
            self._in, self._out, server_side=server_side, server_hostname=None if server_side else server_hostname
        )
        if initial:
            self._in.write(bytes(initial))
        self._closed = False

    async def _flush(self) -> None:
        data = self._out.read()
        if data:
            self.writer.write(data)
            await self.writer.drain()

    async def handshake(self, timeout: float = config.TLS_HANDSHAKE_TIMEOUT) -> None:
        while True:
            try:
                self.sslobj.do_handshake()
                break
            except ssl.SSLWantReadError:
                await self._flush()
                data = await asyncio.wait_for(self.reader.read(config.BUF_SIZE), timeout)
                if not data:
                    raise ConnectionError("TLS 握手中对方断开了连接")
                self._in.write(data)
            except ssl.SSLWantWriteError:
                await self._flush()
        await self._flush()

    async def read(self, n: int = 65536) -> bytes:
        while True:
            try:
                data = self.sslobj.read(n)
                await self._flush()
                return data
            except ssl.SSLWantReadError:
                await self._flush()
                chunk = await self.reader.read(max(n, 65536))
                if not chunk:
                    return b""
                self._in.write(chunk)
            except (ssl.SSLZeroReturnError, ssl.SSLError):
                return b""

    async def write(self, data: bytes) -> None:
        view = memoryview(data)
        while len(view) > 0:
            try:
                written = self.sslobj.write(view)
                view = view[written:]
            except ssl.SSLWantWriteError:
                await self._flush()
            except ssl.SSLWantReadError:
                await self._flush()
        await self._flush()

    async def drain(self) -> None:
        await self._flush()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.writer.close()
        except Exception:
            pass

    def is_closing(self) -> bool:
        return self._closed or self.writer.is_closing()


# ────────────────────────────── 缓冲读取器 ──────────────────────────────
class Buffered:
    """给任意带 read() 的流加一层缓冲，方便读 HTTP 头 / 行 / 定长体。"""

    def __init__(self, stream):
        self.s = stream
        self.buf = bytearray()

    async def _fill(self) -> None:
        chunk = await self.s.read(65536)
        if not chunk:
            raise ConnectionError("连接被对端关闭")
        self.buf += chunk

    async def read_until(self, marker: bytes = b"\r\n\r\n", limit: int = config.MAX_HEADER) -> bytes:
        while True:
            idx = self.buf.find(marker)
            if idx >= 0:
                out = bytes(self.buf[: idx + len(marker)])
                del self.buf[: idx + len(marker)]
                return out
            if len(self.buf) > limit:
                raise ValueError("HTTP 头部过大")
            await self._fill()

    async def readline(self, limit: int = 8192) -> bytes:
        return await self.read_until(b"\r\n", limit)

    async def read(self, n: int = 65536) -> bytes:
        if self.buf:
            out = bytes(self.buf[:n])
            del self.buf[:n]
            return out
        return await self.s.read(n)

    async def read_exact(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            chunk = await self.read(min(65536, n - len(out)))
            if not chunk:
                raise ConnectionError("流提前结束")
            out += chunk
        return bytes(out)

    def buffered(self) -> int:
        return len(self.buf)


# ────────────────────────────── 上游连接 ──────────────────────────────
@dataclass
class Conn:
    """到真实上游的一条连接（TLS 或明文）。"""

    reader: object
    writer: object
    stream: object = None
    ip: str = ""
    host: str = ""
    port: int = 443
    tls: bool = True
    created: float = field(default_factory=time.monotonic)
    last_used: float = field(default_factory=time.monotonic)
    uses: int = 0
    key: str = ""
    closed: bool = False

    async def write(self, data: bytes) -> None:
        self.writer.write(data)
        await self.writer.drain()
        self.last_used = time.monotonic()

    async def read(self, n: int = 65536) -> bytes:
        if self.stream is not None:
            return await self.stream.read(n)
        return await self.reader.read(n)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            if self.stream is not None:
                self.stream.close()
            else:
                self.writer.close()
        except Exception:
            pass

    def is_closing(self) -> bool:
        try:
            return self.closed or self.writer.is_closing()
        except Exception:
            return True