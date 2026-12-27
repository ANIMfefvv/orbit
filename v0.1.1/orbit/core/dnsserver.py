"""本地 DNS 服务（「DNS 模式」）：命中域名返回 127.0.0.1（TTL 60），其余域名原样转发给上游明文 DNS。"""
from __future__ import annotations

import asyncio
import socket
import struct
from typing import Callable

from . import config, logfile


def _parse_question(data: bytes) -> tuple[int, str, int, int] | None:
    """返回 (qtype, qname, question_end_offset, flags)。"""
    if len(data) < 12:
        return None
    _qid, flags, qd, _an, _ns, _ar = struct.unpack("!HHHHHH", data[:12])
    if qd < 1:
        return None
    off = 12
    labels: list[str] = []
    try:
        while True:
            ln = data[off]
            if ln == 0:
                off += 1
                break
            if ln & 0xC0:
                return None
            labels.append(data[off + 1 : off + 1 + ln].decode("ascii", "replace"))
            off += 1 + ln
            if off >= len(data):
                return None
        qtype, _qclass = struct.unpack("!HH", data[off : off + 4])
        off += 4
        return qtype, ".".join(labels).lower(), off, flags
    except (IndexError, struct.error):
        return None


def _build_reply(query: bytes, qtype: int, qname: str, q_end: int, flags: int) -> bytes:
    qid = struct.unpack("!H", query[:2])[0]
    rd = flags & 0x0100
    question = query[12:q_end]
    if qtype == 1:  # A → 127.0.0.1
        header = struct.pack("!HHHHHH", qid, 0x8080 | rd, 1, 1, 0, 0)
        answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4) + socket.inet_aton("127.0.0.1")
        return header + question + answer
    # AAAA / HTTPS / 其它：返回空应答（NOERROR），防止客户端绕过本地解析
    header = struct.pack("!HHHHHH", qid, 0x8080 | rd, 1, 0, 0, 0)
    return header + question


def _build_error(query: bytes, rcode: int = 2) -> bytes:
    qid = struct.unpack("!H", query[:2])[0] if len(query) >= 2 else 0
    return struct.pack("!HHHHHH", qid, 0x8080 | rcode, 0, 0, 0, 0)


def _udp_forward_sync(server: str, query: bytes, timeout: float) -> bytes:
    family = socket.AF_INET6 if ":" in server else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(query, (server, 53))
        data, _ = sock.recvfrom(4096)
        return data


class _UdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, server: "DnsServer"):
        self.server = server

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        asyncio.ensure_future(self.server._handle_udp(data, addr, self.transport))

    def error_received(self, exc):  # pragma: no cover
        pass


class DnsServer:
    def __init__(self, matcher: Callable[[str], bool], upstreams: Callable[[], list[str]]):
        """matcher(host)：该域名是否应指向本机；upstreams()：未命中域名转发用的明文 DNS 列表。"""
        self.matcher = matcher
        self.upstreams = upstreams
        self._udp = None
        self._tcp: asyncio.AbstractServer | None = None
        self.bound = False
        self.stats = {"hits": 0, "forwarded": 0, "errors": 0}
        self._rr = 0

    def _pick_upstream(self) -> list[str]:
        try:
            ups = [u for u in self.upstreams() if u and ":" not in u and "/" not in u]
        except Exception:
            ups = []
        if not ups:
            ups = [u for u in config.PLAIN_DNS_SERVERS]
        self._rr = (self._rr + 1) % len(ups)
        return ups[self._rr :] + ups[: self._rr]

    async def _answer(self, query: bytes) -> bytes:
        parsed = _parse_question(query)
        if parsed is None:
            self.stats["errors"] += 1
            return _build_error(query, 1)  # FORMERR
        qtype, qname, q_end, flags = parsed
        try:
            hit = bool(self.matcher(qname))
        except Exception:
            hit = False
        if hit:
            self.stats["hits"] += 1
            return _build_reply(query, qtype, qname, q_end, flags)
        self.stats["forwarded"] += 1
        for ups in self._pick_upstream():
            try:
                return await asyncio.wait_for(asyncio.to_thread(_udp_forward_sync, ups, query, 3.0), 3.5)
            except Exception:
                continue
        self.stats["errors"] += 1
        return _build_error(query, 2)  # SERVFAIL

    async def _handle_udp(self, data: bytes, addr, transport) -> None:
        try:
            resp = await self._answer(data)
            transport.sendto(resp, addr)
        except Exception:
            pass

    async def _handle_tcp(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                try:
                    head = await asyncio.wait_for(reader.readexactly(2), 10.0)
                except Exception:
                    return
                ln = struct.unpack("!H", head)[0]
                try:
                    query = await asyncio.wait_for(reader.readexactly(ln), 10.0)
                except Exception:
                    return
                resp = await self._answer(query)
                writer.write(struct.pack("!H", len(resp)) + resp)
                await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def start(self, host: str = config.BIND_HOST, port: int = 53, ipv6: bool = False) -> None:
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(lambda: _UdpProtocol(self), local_addr=(host, port))
        self._udp = transport
        self._tcp = await asyncio.start_server(self._handle_tcp, host, port)
        if ipv6:
            try:
                t6, _ = await loop.create_datagram_endpoint(lambda: _UdpProtocol(self), local_addr=("::1", port))
                self._udp6 = t6
            except Exception as exc:
                logfile.debug(f"IPv6 DNS 监听跳过：{exc}", "DNS")
        self.bound = True
        logfile.info(f"本地 DNS 已启动：{host}:{port}（UDP + TCP）", "DNS")

    async def stop(self) -> None:
        self.bound = False
        try:
            if self._udp is not None:
                self._udp.close()
                self._udp = None
            u6 = getattr(self, "_udp6", None)
            if u6 is not None:
                u6.close()
                self._udp6 = None
            if self._tcp is not None:
                self._tcp.close()
                await self._tcp.wait_closed()
                self._tcp = None
        except Exception:
            pass