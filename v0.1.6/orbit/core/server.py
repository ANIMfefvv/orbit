"""本地代理服务器核心：HTTPS(443, SNI 终结/透传) / HTTP(80) / Git(9418) / HTTP 正向代理(38457)。

数据流：
  客户端 ──TLS(Orbit 证书)──▶ 本模块 ──TLS(校验上游证书)──▶ 线路(CDN IP / 域名 / SOCKS5 / HTTP 代理) ──▶ GitHub
"""
from __future__ import annotations

import asyncio
import ipaddress
import ssl
import struct
import time
from dataclasses import dataclass

from . import config, logfile
from .certs import verify_peer
from .lines import line_alive, line_usable
from .tlsio import Buffered, Conn, TlsStream, client_hello_sni

HOP_BY_HOP = {
    "connection",
    "proxy-connection",
    "keep-alive",
    "te",
    "trailer",
    "upgrade",
    "proxy-authenticate",
    "proxy-authorization",
}
IDEMPOTENT = ("GET", "HEAD", "OPTIONS", "PUT", "DELETE", "TRACE")
PAC_PATHS = ("/proxy.pac", "/pac", "http://orbit.pac/", "http://127.0.0.1/proxy.pac")


# ────────────────────────────── HTTP 数据结构 ──────────────────────────────
@dataclass
class Request:
    method: str
    target: str
    version: str
    headers: list
    raw_head: bytes = b""


@dataclass
class Response:
    version: str
    status: int
    reason: str
    headers: list
    raw_head: bytes = b""


@dataclass
class Target:
    kind: str  # direct | socks5 | http_proxy
    ip: str = ""
    port: int = 443
    proxy_host: str = ""
    proxy_port: int = 0
    line_id: str = ""
    score: float = 0.0
    label: str = ""
    timeout: float = 0.0  # 该候选的建连超时（秒）；0=用 connect_timeout
    record: bool = True  # 成功/失败是否计入线路评分与冷却（借道候选不计，避免拖累线路本身）


class _ClientAbort(Exception):
    """响应已经部分发给客户端，只能直接关闭连接。"""


def _hdr(headers: list, name: str) -> str:
    lname = name.lower()
    for k, v in headers:
        if k.lower() == lname:
            return v
    return ""


def _parse_headers(lines: list) -> list:
    headers: list = []
    for ln in lines:
        if not ln:
            continue
        if ln[0] in " \t" and headers:
            k, v = headers[-1]
            headers[-1] = (k, v + " " + ln.strip())
            continue
        if ":" in ln:
            k, v = ln.split(":", 1)
            headers.append((k.strip(), v.strip()))
    return headers


def parse_request(head: bytes) -> Request:
    text = head.decode("latin-1")
    lines = text.split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) < 2:
        raise ValueError("非法的请求行")
    method = parts[0].upper()
    target = parts[1]
    version = parts[2] if len(parts) > 2 else "HTTP/1.1"
    return Request(method, target, version, _parse_headers(lines[1:]), head)


def parse_response_head(head: bytes) -> Response:
    text = head.decode("latin-1")
    lines = text.split("\r\n")
    parts = lines[0].split(" ", 2)
    version = parts[0] if parts else "HTTP/1.1"
    status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 502
    reason = parts[2] if len(parts) > 2 else ""
    return Response(version, status, reason, _parse_headers(lines[1:]), head)


def build_head(first_line: str, headers: list) -> bytes:
    return (first_line + "\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers) + "\r\n").encode("latin-1", "replace")


def build_response_head(resp: Response, headers: list) -> bytes:
    return build_head(f"{resp.version} {resp.status} {resp.reason}", headers)


def _origin_form(target: str) -> str:
    if target.startswith("http://") or target.startswith("https://"):
        after = target.split("://", 1)[1]
        return "/" + after.split("/", 1)[1] if "/" in after else "/"
    return target


def _split_authority(target: str) -> tuple[str, int]:
    """从 absolute-form 或 CONNECT 的 host:port 里取主机和端口。"""
    hostport = target
    if "://" in hostport:
        hostport = hostport.split("://", 1)[1]
    hostport = hostport.split("/", 1)[0]
    if hostport.startswith("["):
        host, _, rest = hostport.partition("]")
        host = host[1:]
        port = int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else 443
        return host, port
    if ":" in hostport:
        h, p = hostport.rsplit(":", 1)
        if p.isdigit():
            return h, int(p)
    return hostport, 443


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


class PrefillReader:
    """把已经读出来的首段字节塞回流前面。"""

    def __init__(self, first: bytes, reader):
        self.first = first
        self.reader = reader

    async def read(self, n: int = 65536) -> bytes:
        if self.first:
            out = self.first[:n]
            self.first = self.first[n:]
            return out
        return await self.reader.read(n)


class ConnReader:
    """把 Conn 包装成带 read() 的流，供 Buffered 使用。"""

    def __init__(self, conn: Conn, initial: bytes = b""):
        self.conn = conn
        self.buf = bytearray(initial)

    async def read(self, n: int = 65536) -> bytes:
        if self.buf:
            out = bytes(self.buf[:n])
            del self.buf[:n]
            return out
        return await self.conn.read(n)


class ClientOut:
    """统一的『写回客户端』接口：普通 asyncio 流或 TlsStream 均可。"""

    __slots__ = ("writer", "stream")

    def __init__(self, writer=None, stream=None):
        self.writer = writer
        self.stream = stream

    async def write(self, data: bytes) -> None:
        if self.stream is not None:
            await self.stream.write(data)
        elif self.writer is not None:
            self.writer.write(data)
            await self.writer.drain()

    def close(self) -> None:
        try:
            if self.stream is not None:
                self.stream.close()
            elif self.writer is not None:
                self.writer.close()
        except Exception:
            pass


# ────────────────────────────── 连接池 ──────────────────────────────
class ConnPool:
    """按 (host, port, tls) 分组缓存到 GitHub 的空闲连接（每个域 2 条、TTL 300s、单连接最多 100 次）。"""

    def __init__(self, settings):
        self.settings = settings
        self.idle: dict[str, list[Conn]] = {}
        self.sem: asyncio.Semaphore | None = None
        self.max_age = float(settings.get("pool_max_age", 300.0))
        self.max_per_key = 2
        self.max_uses = 100

    def bind(self) -> None:
        self.sem = asyncio.Semaphore(max(1, int(self.settings.get("pool_max_requests", 100))))

    async def acquire_slot(self) -> None:
        if self.sem is not None:
            await self.sem.acquire()

    def release_slot(self) -> None:
        if self.sem is not None:
            self.sem.release()

    def get_idle(self, key: str) -> Conn | None:
        lst = self.idle.get(key)
        if not lst:
            return None
        now = time.monotonic()
        while lst:
            c = lst.pop()
            if c.closed or (now - c.created) > self.max_age or c.uses >= self.max_uses:
                c.close()
                continue
            try:
                if c.reader.at_eof():
                    c.close()
                    continue
            except Exception:
                pass
            return c
        return None

    def put(self, key: str, conn: Conn) -> None:
        conn.last_used = time.monotonic()
        lst = self.idle.setdefault(key, [])
        while len(lst) >= self.max_per_key:
            lst.pop(0).close()
        lst.append(conn)

    def clear(self) -> None:
        for lst in self.idle.values():
            for c in lst:
                c.close()
        self.idle.clear()


# ────────────────────────────── 服务器 ──────────────────────────────
class Server:
    def __init__(self, hub):
        """hub 需提供：settings / certs / resolver / lines / usage / note_result(line_id, ok, ms) / client_ctx()。"""
        self.hub = hub
        self.settings = hub.settings
        self.certs = hub.certs
        self.pool = ConnPool(self.settings)
        self.stats = {"tunnels": 0, "mitm": 0, "requests": 0, "errors": 0}

    # ══════════════ 基础工具 ══════════════
    def _timeout(self, name: str, default: float) -> float:
        try:
            return float(self.settings.get(name, default))
        except (TypeError, ValueError):
            return default

    def _wants_keepalive(self, req: Request) -> bool:
        conn_hdr = _hdr(req.headers, "connection").lower()
        if req.version.upper() == "HTTP/1.0":
            return "keep-alive" in conn_hdr
        return "close" not in conn_hdr

    def _effective_score(self, ln) -> float:
        if getattr(ln, "last_tested", 0) == 0:
            return 0.6
        return ln.score if ln.score > 0 else 0.05

    async def _targets(self, host: str, port: int) -> list[Target]:
        host = host.lower().rstrip(".")
        if _is_ip(host):
            return [Target("direct", ip=host, port=port, score=1.0, label="直连 IP")]
        out: list[Target] = []
        seen: set = set()
        if self.certs._is_known(host):
            ct = self._timeout("connect_timeout", 8.0)
            limit = self.hub.lines.limit_ms() if hasattr(self.hub.lines, "limit_ms") else 150.0
            # v0.1.6：候选按「桶」分层——自身达标(4) > 自身较慢(3) > 借道达标(2) > 借道较慢(1.5) > 系统 DNS(1.0) > 直连域名(0.5)
            # 旧版只认达标线路，一旦达标 0 条（延迟门槛下很常见）或域名没有专属线路（githubassets / avatars …），
            # 页面资源就只能落到系统 DNS 的死 IP 上逐条超时 → 浏览器「一直转圈进不去」。
            alive = []
            try:
                src = self.hub.lines.alive() if hasattr(self.hub.lines, "alive") else self.hub.lines.qualifying()
                alive = [ln for ln in src if line_alive(ln)]
            except Exception:
                alive = []
            borrow_ok = host in config.BORROW_HOSTS
            plan: list[tuple] = []
            for ln in alive:
                doms = getattr(ln, "domains", None) or []
                own = (not doms) or (host in doms)
                if not own and not borrow_ok:
                    continue
                fast = line_usable(ln, limit)
                if own:
                    plan.append((ln, 4.0 if fast else 3.0, "" if fast else "（较慢）", ct, True))
                else:
                    plan.append((ln, 2.0 if fast else 1.5, "（借用）" if fast else "（借用·较慢）", min(ct, 5.0 if fast else 4.0), False))
            for ln, bucket, suffix, timeout, record in plan:
                eff = self._effective_score(ln)
                score = bucket + min(max(eff, 0.0), 9.9999) / 100000.0
                label = f"{ln.name}{suffix}"
                if ln.kind == "ip":
                    key = ("direct", ln.host.lower())
                    t = Target("direct", ip=ln.host, port=port, line_id=ln.id, score=score, label=label, timeout=timeout, record=record)
                elif ln.kind == "domain":
                    last_ip = getattr(ln, "last_ip", "")
                    if not last_ip:
                        continue
                    key = ("direct", last_ip)
                    t = Target("direct", ip=last_ip, port=port, line_id=ln.id, score=score, label=label, timeout=timeout, record=record)
                elif ln.kind == "socks":
                    key = ("socks5", ln.host, ln.port)
                    t = Target("socks5", proxy_host=ln.host, proxy_port=ln.port, line_id=ln.id, score=score, label=label, timeout=timeout, record=record)
                else:
                    key = ("http_proxy", ln.host, ln.port)
                    t = Target("http_proxy", proxy_host=ln.host, proxy_port=ln.port, line_id=ln.id, score=score, label=label, timeout=timeout, record=record)
                if key in seen:
                    continue
                seen.add(key)
                out.append(t)
        # 兜底：DoH 解析出的其它 IP（最多 3 个）与直连域名；超时收紧到 ≤3 秒，避免死 IP 把整页请求拖住几十秒
        fb_timeout = min(self._timeout("connect_timeout", 8.0), 3.0)
        try:
            ips = await self.hub.resolver.resolve_all(host)
        except Exception:
            ips = []
        for ip in (ips or [])[:3]:
            if not ip:
                continue
            key = ("direct", ip)
            if key not in seen:
                seen.add(key)
                out.append(Target("direct", ip=ip, port=port, score=1.0, label="系统 DNS", timeout=fb_timeout))
        key = ("direct", host)
        if key not in seen:
            out.append(Target("direct", ip=host, port=port, score=0.5, label="直连域名", timeout=fb_timeout))
        out.sort(key=lambda t: t.score, reverse=True)
        return out

    # ══════════════ 拨号 ══════════════
    async def _dial_socks5(self, p_host: str, p_port: int, host: str, port: int, timeout: float):
        reader, writer = await asyncio.wait_for(asyncio.open_connection(p_host, p_port, limit=65536), timeout)
        try:
            writer.write(b"\x05\x01\x00")
            await writer.drain()
            resp = await asyncio.wait_for(reader.readexactly(2), timeout)
            if resp[0] != 5 or resp[1] != 0:
                raise ConnectionError("SOCKS5 握手失败")
            try:
                host_b = host.encode("idna")
            except UnicodeError:
                host_b = host.encode("ascii", "ignore")
            if len(host_b) > 255:
                raise ConnectionError("SOCKS5 域名过长")
            writer.write(b"\x05\x01\x00\x03" + bytes([len(host_b)]) + host_b + struct.pack("!H", port))
            await writer.drain()
            hdr = await asyncio.wait_for(reader.readexactly(4), timeout)
            if hdr[1] != 0:
                raise ConnectionError(f"SOCKS5 连接被拒绝（code={hdr[1]}）")
            atyp = hdr[3]
            if atyp == 1:
                await asyncio.wait_for(reader.readexactly(6), timeout)
            elif atyp == 3:
                ln = (await asyncio.wait_for(reader.readexactly(1), timeout))[0]
                await asyncio.wait_for(reader.readexactly(ln + 2), timeout)
            elif atyp == 4:
                await asyncio.wait_for(reader.readexactly(18), timeout)
            else:
                raise ConnectionError("SOCKS5 响应格式异常")
            return reader, writer
        except Exception:
            try:
                writer.close()
            except Exception:
                pass
            raise

    async def _dial_http_proxy(self, p_host: str, p_port: int, host: str, port: int, timeout: float):
        reader, writer = await asyncio.wait_for(asyncio.open_connection(p_host, p_port, limit=65536), timeout)
        try:
            req = f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\nProxy-Connection: keep-alive\r\n\r\n".encode("latin-1")
            writer.write(req)
            await writer.drain()
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout)
            first = head.split(b"\r\n", 1)[0].split(b" ")
            if len(first) < 2 or not first[1].startswith(b"2"):
                raise ConnectionError(f"HTTP 代理 CONNECT 失败：{head.split(b'\r\n', 1)[0].decode('latin-1')}")
            return reader, writer
        except Exception:
            try:
                writer.close()
            except Exception:
                pass
            raise

    def _domain_rule(self, host: str):
        """取域名对应的连接策略（tls_sni / ignore_cert / forward 等）。"""
        ds = getattr(self.hub, "domain_set", None)
        if ds is None:
            return None
        try:
            return ds.match(host)
        except Exception:
            return None

    async def _upgrade_upstream_tls(self, host: str, writer, timeout: float) -> None:
        ctx = self.hub.client_ctx()
        rule = self._domain_rule(host)
        sni: str | None = host
        ignore_cert = False
        if rule is not None:
            ignore_cert = bool(getattr(rule, "ignore_cert", False))
            ts = getattr(rule, "tls_sni", True)
            if ts is False:
                # 不带 SNI 握手（原版 ghx 对 github.com 的策略：避免域名触发连接重置）
                sni = None
            elif isinstance(ts, str) and ts:
                sni = ts
        await asyncio.wait_for(writer.start_tls(ctx, server_hostname=sni, ssl_handshake_timeout=timeout), timeout + 1.0)
        sslobj = writer.get_extra_info("ssl_object")
        if sslobj is None:
            raise ssl.SSLError(f"{host} 上游 TLS 握手失败")
        if not verify_peer(sslobj, host) and not ignore_cert:
            raise ssl.SSLCertVerificationError(f"{host} 的上游证书与主机名不匹配")

    async def _dial_timed(self, target: Target, host: str, port: int, tls: bool):
        timeout = self._timeout("connect_timeout", 8.0)
        if target.timeout and target.timeout > 0:
            timeout = min(timeout, target.timeout)
        t0 = time.monotonic()
        try:
            if target.kind == "direct":
                reader, writer = await asyncio.wait_for(asyncio.open_connection(target.ip, port, limit=65536), timeout)
            elif target.kind == "socks5":
                reader, writer = await self._dial_socks5(target.proxy_host, target.proxy_port, host, port, timeout)
            else:
                reader, writer = await self._dial_http_proxy(target.proxy_host, target.proxy_port, host, port, timeout)
            if tls:
                try:
                    await self._upgrade_upstream_tls(host, writer, timeout)
                except Exception:
                    try:
                        writer.close()
                    except Exception:
                        pass
                    raise
        except Exception:
            if target.line_id and target.record:
                self.hub.note_result(target.line_id, False, None)
            raise
        ms = (time.monotonic() - t0) * 1000
        if target.line_id and target.record:
            self.hub.note_result(target.line_id, True, ms)
        return reader, writer, target, ms

    @staticmethod
    def _close_late(task: asyncio.Task) -> None:
        if task.cancelled():
            return
        try:
            res = task.result()
        except Exception:
            return
        try:
            res[1].close()
        except Exception:
            pass

    async def _open_conn(self, host: str, port: int, tls: bool, deadline: float | None = None) -> Conn:
        targets = await self._targets(host, port)
        if not targets:
            raise ConnectionError(f"没有可用线路访问 {host}")
        timeout = self._timeout("connect_timeout", 8.0)
        now = time.monotonic()
        # 重试总预算（来自 _exchange_loop）比默认上限更紧时，以预算为准，避免多次尝试叠加成几十秒无响应
        cap = now + max(timeout * 2, 10.0)
        deadline = cap if deadline is None else min(cap, deadline)
        width = 2 if self.settings.get("hedge", True) else 1
        delay = config.HEDGE_DELAY
        pending: set = set()
        idx = 0

        def launch() -> None:
            nonlocal idx
            pending.add(asyncio.create_task(self._dial_timed(targets[idx], host, port, tls)))
            idx += 1

        while len(pending) < width and idx < len(targets):
            launch()
        try:
            while pending:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise ConnectionError(f"连接 {host}:{port} 超时")
                # 所有候选都已发出后，等待时间以剩余预算为上限（旧版这里传 None，会一直等到内部超时）
                wait_t = min(delay, left) if idx < len(targets) else left
                done, pending = await asyncio.wait(pending, timeout=wait_t, return_when=asyncio.FIRST_COMPLETED)
                winner = None
                for t in done:
                    if t.cancelled():
                        continue
                    exc = t.exception()
                    if exc is None:
                        winner = t.result()
                        break
                if winner is not None:
                    for t in list(pending):
                        t.cancel()
                        self._close_late(t)
                    pending = set()
                    reader, writer, target, _ms = winner
                    return Conn(
                        reader=reader,
                        writer=writer,
                        stream=None,
                        ip=target.ip or target.proxy_host,
                        host=host,
                        port=port,
                        tls=tls,
                        key=f"{host}:{port}:{1 if tls else 0}",
                    )
                if time.monotonic() > deadline:
                    raise ConnectionError(f"连接 {host}:{port} 超时")
                if idx < len(targets) and len(pending) < width:
                    launch()
            raise ConnectionError(f"所有线路都无法连接 {host}:{port}")
        finally:
            for t in list(pending):
                t.cancel()
                self._close_late(t)

    async def _acquire(self, host: str, port: int, tls: bool, deadline: float | None = None) -> tuple[Conn, bool]:
        key = f"{host}:{port}:{1 if tls else 0}"
        await self.pool.acquire_slot()
        try:
            if self.settings.get("pool", True):
                pooled = self.pool.get_idle(key)
                if pooled is not None:
                    return pooled, True
            conn = await self._open_conn(host, port, tls, deadline=deadline)
            return conn, False
        except Exception:
            self.pool.release_slot()
            raise

    def _discard(self, conn: Conn, pooled: bool) -> None:
        try:
            conn.close()
        finally:
            self.pool.release_slot()

    # ══════════════ HTTP 转发 ══════════════
    def _outgoing_headers(self, req: Request, host: str, upgrade: bool) -> list:
        conn_tokens = {t.strip().lower() for t in _hdr(req.headers, "connection").split(",") if t.strip()}
        drop = set(HOP_BY_HOP) | conn_tokens
        drop.discard("upgrade")
        out = []
        has_host = False
        for k, v in req.headers:
            lk = k.lower()
            if lk == "expect":
                continue
            if lk == "accept-encoding":
                continue
            if lk in drop:
                if lk == "upgrade" and upgrade:
                    out.append((k, v))
                continue
            if lk == "host":
                has_host = True
            out.append((k, v))
        if not has_host:
            out.append(("Host", host))
        out.append(("Accept-Encoding", "identity"))
        if upgrade:
            out.append(("Connection", "Upgrade"))
        else:
            out.append(("Connection", "keep-alive" if self.settings.get("pool", True) else "close"))
        return out

    def _filter_response_headers(self, headers: list, client_keep: bool, upgrade: bool = False) -> list:
        conn_tokens = {t.strip().lower() for t in _hdr(headers, "connection").split(",") if t.strip()}
        drop = (set(HOP_BY_HOP) | conn_tokens) - {"upgrade"}
        out = []
        for k, v in headers:
            if k.lower() in drop:
                continue
            out.append((k, v))
        if upgrade:
            out.append(("Connection", "Upgrade"))
        else:
            out.append(("Connection", "keep-alive" if client_keep else "close"))
        return out

    async def _send_error(self, out: ClientOut, code: int, msg: str) -> None:
        body = f"Orbit 轨道：{msg}\n".encode("utf-8")
        reasons = {400: "Bad Request", 502: "Bad Gateway", 504: "Gateway Timeout"}
        head = (
            f"HTTP/1.1 {code} {reasons.get(code, 'Error')}\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        ).encode("latin-1")
        await out.write(head + body)

    async def _prepare_request_body(self, client: Buffered, out: ClientOut, req: Request) -> tuple[str, object]:
        te = _hdr(req.headers, "transfer-encoding").lower()
        cl = _hdr(req.headers, "content-length").strip()
        n = int(cl) if cl.isdigit() else 0
        has_body = ("chunked" in te) or n > 0
        if has_body and "100-continue" in _hdr(req.headers, "expect").lower():
            await out.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        if "chunked" in te:
            return "stream", ("chunked", 0)
        if n <= 0:
            return "full", b""
        max_replay = int(self.settings.get("max_replay_kb", 64)) * 1024
        allow = req.method in IDEMPOTENT or bool(self.settings.get("retry_non_idempotent", True))
        if allow and n <= max_replay:
            return "full", await client.read_exact(n)
        return "stream", ("fixed", n)

    async def _send_stream_body(self, client: Buffered, conn: Conn, spec, timeout: float) -> None:
        kind, n = spec
        if kind == "fixed":
            remaining = n
            while remaining > 0:
                chunk = await asyncio.wait_for(client.read(min(65536, remaining)), timeout)
                if not chunk:
                    raise ConnectionError("客户端请求体提前结束")
                await conn.write(chunk)
                remaining -= len(chunk)
            return
        while True:
            line = await asyncio.wait_for(client.read_until(b"\r\n", 8192), timeout)
            await conn.write(line)
            size = int(line.split(b";")[0].strip() or b"0", 16)
            if size == 0:
                while True:
                    tl = await asyncio.wait_for(client.read_until(b"\r\n", 8192), timeout)
                    await conn.write(tl)
                    if tl in (b"\r\n", b"\n"):
                        return
            remaining = size + 2
            while remaining > 0:
                chunk = await asyncio.wait_for(client.read(min(65536, remaining)), timeout)
                if not chunk:
                    raise ConnectionError("客户端分块请求体提前结束")
                await conn.write(chunk)
                remaining -= len(chunk)

    async def _relay_chunked(self, src: Buffered, write, timeout: float | None) -> int:
        total = 0
        while True:
            coro = src.read_until(b"\r\n", 8192)
            line = await (asyncio.wait_for(coro, timeout) if timeout else coro)
            await write(line)
            total += len(line)
            size = int(line.split(b";")[0].strip() or b"0", 16)
            if size == 0:
                while True:
                    coro = src.read_until(b"\r\n", 8192)
                    tl = await (asyncio.wait_for(coro, timeout) if timeout else coro)
                    await write(tl)
                    total += len(tl)
                    if tl in (b"\r\n", b"\n"):
                        return total
            remaining = size + 2
            while remaining > 0:
                n = min(65536, remaining)
                coro = src.read(n)
                chunk = await (asyncio.wait_for(coro, timeout) if timeout else coro)
                if not chunk:
                    raise ConnectionError("分块数据提前结束")
                await write(chunk)
                total += len(chunk)
                remaining -= len(chunk)

    async def _relay_response_body(self, up: Buffered, out: ClientOut, method: str, status: int, headers: list, timeout: float | None) -> int:
        if method == "HEAD" or status in (204, 304) or 100 <= status < 200:
            return 0
        te = _hdr(headers, "transfer-encoding").lower()
        if "chunked" in te:
            return await self._relay_chunked(up, out.write, timeout)
        cl = _hdr(headers, "content-length").strip()
        if cl.isdigit():
            remaining = int(cl)
            total = 0
            while remaining > 0:
                n = min(65536, remaining)
                coro = up.read(n)
                chunk = await (asyncio.wait_for(coro, timeout) if timeout else coro)
                if not chunk:
                    raise ConnectionError("上游响应体提前结束")
                await out.write(chunk)
                total += len(chunk)
                remaining -= len(chunk)
            return total
        # close 分隔的响应：读到 EOF 为止
        total = 0
        while True:
            coro = up.read(65536)
            chunk = await (asyncio.wait_for(coro, timeout) if timeout else coro)
            if not chunk:
                return total
            await out.write(chunk)
            total += len(chunk)

    async def _relay_bidirectional(self, client: Buffered, out: ClientOut, up: Buffered, conn: Conn) -> None:
        async def c2u() -> None:
            try:
                while True:
                    data = await client.read(65536)
                    if not data:
                        return
                    await conn.write(data)
            except (OSError, ConnectionError, asyncio.IncompleteReadError):
                return

        async def u2c() -> None:
            try:
                while True:
                    data = await up.read(65536)
                    if not data:
                        return
                    await out.write(data)
            except (OSError, ConnectionError, asyncio.IncompleteReadError):
                return

        tasks = [asyncio.create_task(c2u()), asyncio.create_task(u2c())]
        try:
            done, pend = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pend:
                t.cancel()
            await asyncio.gather(*pend, return_exceptions=True)
            for t in done:
                t.exception() if not t.cancelled() else None
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()

    async def _do_http(self, conn: Conn, pooled: bool, client: Buffered, out: ClientOut, req: Request, body_mode, host: str, port: int, req_keep: bool) -> bool:
        """执行一次请求/响应；返回客户端连接是否应关闭。响应开始后出错抛 _ClientAbort。"""
        upgrade = bool(_hdr(req.headers, "upgrade")) and "upgrade" in _hdr(req.headers, "connection").lower()
        timeout = self._timeout("response_timeout", 30.0)
        out_headers = self._outgoing_headers(req, host, upgrade)
        head_bytes = build_head(f"{req.method} {_origin_form(req.target)} HTTP/1.1", out_headers)
        up = Buffered(ConnReader(conn))
        mode, payload = body_mode
        try:
            if mode == "full":
                await conn.write(head_bytes + payload)
            else:
                await conn.write(head_bytes)
                await self._send_stream_body(client, conn, payload, timeout)
            raw = await asyncio.wait_for(up.read_until(b"\r\n\r\n", config.MAX_HEADER), timeout)
            resp = parse_response_head(raw)
        except Exception:
            self._discard(conn, pooled)
            raise
        conn.uses += 1
        self.stats["requests"] += 1
        if resp.status == 101:
            hdrs = self._filter_response_headers(resp.headers, True, upgrade=True)
            await out.write(build_response_head(resp, hdrs))
            try:
                await self._relay_bidirectional(client, out, up, conn)
            finally:
                conn.close()
            return True
        body_te = _hdr(resp.headers, "transfer-encoding").lower()
        cl = _hdr(resp.headers, "content-length").strip()
        conn_hdr = _hdr(resp.headers, "connection").lower()
        no_body = req.method == "HEAD" or resp.status in (204, 304) or 100 <= resp.status < 200
        framed = no_body or ("chunked" in body_te) or cl.isdigit()
        upstream_keep = ("close" not in conn_hdr) and (resp.version.upper() == "HTTP/1.1" or "keep-alive" in conn_hdr)
        client_keep = req_keep if framed else False
        hdrs = self._filter_response_headers(resp.headers, client_keep, upgrade=False)
        ctype = _hdr(resp.headers, "content-type").lower()
        relay_timeout: float | None = None if "text/event-stream" in ctype else timeout
        try:
            await out.write(build_response_head(resp, hdrs))
            down = await self._relay_response_body(up, out, req.method, resp.status, resp.headers, relay_timeout)
        except Exception:
            conn.close()
            self.pool.release_slot()
            raise _ClientAbort()
        reusable = framed and upstream_keep and bool(self.settings.get("pool", True)) and not conn.closed
        if reusable:
            self.pool.put(conn.key, conn)
        else:
            conn.close()
            self.pool.release_slot()
        up_bytes = len(head_bytes) + (len(payload) if isinstance(payload, (bytes, bytearray)) else 0)
        try:
            self.hub.usage.add(1, up_bytes, len(raw) + down, 0.0)
        except Exception:
            pass
        return not client_keep

    async def _serve_http_conn(self, client: Buffered, out: ClientOut, host: str, port: int, upstream_tls: bool, first_req: Request | None = None) -> None:
        idle_timeout = 65.0
        while True:
            if first_req is not None:
                req, first_req = first_req, None
            else:
                try:
                    head = await asyncio.wait_for(client.read_until(b"\r\n\r\n", config.MAX_HEADER), idle_timeout)
                except Exception:
                    return
                try:
                    req = parse_request(head)
                except Exception:
                    return
            if not _hdr(req.headers, "host"):
                req.headers.append(("Host", host if port in (80, 443) else f"{host}:{port}"))
            req_keep = self._wants_keepalive(req)
            try:
                body_mode = await self._prepare_request_body(client, out, req)
            except Exception:
                return
            close_client = await self._exchange_loop(client, out, req, body_mode, host, port, upstream_tls, req_keep)
            if close_client or not req_keep:
                return

    async def _exchange_loop(self, client: Buffered, out: ClientOut, req: Request, body_mode, host: str, port: int, upstream_tls: bool, req_keep: bool) -> bool:
        tries = 1 + max(0, int(self.settings.get("retry_attempts", 2)))
        budget = float(self.settings.get("retry_budget", 20.0))
        deadline = time.monotonic() + budget
        attempts = 0
        last_err: Exception | None = None
        if body_mode[0] == "full":
            tries = min(tries, 4)
        while attempts < tries and time.monotonic() < deadline:
            attempts += 1
            try:
                # 把总预算传给建连：一次建连最多花到 deadline，重试不会把等待叠加成几十秒
                conn, pooled = await self._acquire(host, port, upstream_tls, deadline=deadline)
            except Exception as exc:
                last_err = exc
                logfile.debug(f"连接 {host}:{port} 失败：{exc}", "HTTP")
                continue
            try:
                return await self._do_http(conn, pooled, client, out, req, body_mode, host, port, req_keep)
            except _ClientAbort:
                return True
            except (OSError, asyncio.TimeoutError, ConnectionError, ssl.SSLError, asyncio.IncompleteReadError) as exc:
                last_err = exc
                self._discard(conn, pooled)
                logfile.debug(f"请求 {host} 失败（第 {attempts} 次）：{exc}", "HTTP")
                if body_mode[0] == "stream":
                    break
                continue
        self.stats["errors"] += 1
        try:
            await self._send_error(out, 502, f"无法连接 {host}（{type(last_err).__name__ if last_err else '重试超限'}）")
        except Exception:
            pass
        return True

    # ══════════════ 裸 TCP 隧道（无法 MITM 时） ══════════════
    async def _reverse_tcp(self, client: Buffered, out: ClientOut, host: str, port: int, initial: bytes = b"") -> None:
        t0 = time.monotonic()
        try:
            conn = await self._open_conn(host, port, tls=False)
        except Exception as exc:
            logfile.debug(f"隧道 {host}:{port} 连接失败：{exc}", "Tunnel")
            return
        self.stats["tunnels"] += 1
        up_bytes = 0
        down_bytes = 0
        try:
            if initial:
                await conn.write(initial)
                up_bytes += len(initial)
        except Exception:
            conn.close()
            self.pool.release_slot()
            return

        async def c2u() -> None:
            nonlocal up_bytes
            try:
                while True:
                    data = await client.read(65536)
                    if not data:
                        return
                    await conn.write(data)
                    up_bytes += len(data)
            except (OSError, asyncio.IncompleteReadError, ConnectionError):
                return

        async def u2c() -> None:
            nonlocal down_bytes
            try:
                while True:
                    data = await conn.read(65536)
                    if not data:
                        return
                    await out.write(data)
                    down_bytes += len(data)
            except (OSError, asyncio.IncompleteReadError, ConnectionError):
                return

        tasks = [asyncio.create_task(c2u()), asyncio.create_task(u2c())]
        try:
            done, pend = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pend:
                t.cancel()
            await asyncio.gather(*pend, return_exceptions=True)
        finally:
            conn.close()
            self.pool.release_slot()
            try:
                self.hub.usage.add(0, up_bytes, down_bytes, time.monotonic() - t0)
            except Exception:
                pass

    # ══════════════ 隧道分发（443 与 38457 CONNECT 共用） ══════════════
    def _mitm_allowed(self) -> bool:
        """只有系统信任了 Orbit 根证书才做本地 TLS 终止；否则一律原始 TCP 透传（不碰证书）。"""
        try:
            return bool(self.hub.mitm_ready())
        except Exception:
            return False

    async def _dispatch_tunnel(self, reader, writer, out: ClientOut, host: str, port: int) -> None:
        client = Buffered(reader)
        if port == 22:
            # GitHub SSH 走 443 端口（ssh.github.com）
            host, port = "ssh.github.com", 443
        try:
            data = await asyncio.wait_for(client.read(65536), 15.0)
        except Exception:
            out.close()
            return
        if not data:
            out.close()
            return
        is_tls, complete, sni = client_hello_sni(data)
        if not is_tls:
            # 往 443 发明文（很少见）：当 HTTP 处理
            try:
                client.buf[:0] = data
                req = parse_request(await client.read_until(b"\r\n\r\n", config.MAX_HEADER))
                h = _split_authority("http://" + _hdr(req.headers, "host") + "/")[0] if _hdr(req.headers, "host") else host
                await self._serve_http_conn(client, out, h, 443, False, first_req=req)
            except Exception:
                pass
            finally:
                out.close()
            return
        # 等 ClientHello 收完整
        extra = 0
        while not complete and extra < 8 and len(data) < 32768:
            try:
                more = await asyncio.wait_for(reader.read(4096), 5.0)
            except Exception:
                more = b""
            if not more:
                break
            data += more
            extra += 1
            _, complete, sni = client_hello_sni(data)
        if sni and self.certs._is_known(sni) and self._mitm_allowed():
            # 做本地 TLS 终结（MITM），之后按 HTTP 转发
            self.stats["mitm"] += 1
            ctx = self.certs.context_for(sni)
            tls = TlsStream(PrefillReader(b"", reader), writer, ctx, server_side=True, initial=data)
            try:
                await tls.handshake()
                await self._serve_http_conn(Buffered(tls), ClientOut(stream=tls), sni, port, True)
            except Exception as exc:
                logfile.debug(f"MITM {sni} 结束：{type(exc).__name__}: {exc}", "Tunnel")
            finally:
                tls.close()
            return
        # 其它域名：纯透传（按 SNI 或原 host 选择线路）
        target_host = sni or host
        await self._reverse_tcp(client, out, target_host, port, initial=data)
        out.close()

    # ══════════════ 入口：443 ══════════════
    async def handle_443(self, reader, writer) -> None:
        out = ClientOut(writer)
        try:
            first = await asyncio.wait_for(reader.read(65536), 15.0)
            if not first:
                return
            is_tls, complete, sni = client_hello_sni(first)
            if is_tls:
                if not complete:
                    buf = first
                    for _ in range(8):
                        more = await asyncio.wait_for(reader.read(4096), 5.0)
                        if not more:
                            break
                        buf += more
                        _, complete, sni = client_hello_sni(buf)
                        if complete:
                            break
                    first = buf
                if sni and self.certs._is_known(sni) and bool(self.settings.get("tls_probe", True)) and self._mitm_allowed():
                    self.stats["mitm"] += 1
                    ctx = self.certs.context_for(sni)
                    tls = TlsStream(PrefillReader(b"", reader), writer, ctx, server_side=True, initial=first)
                    try:
                        await tls.handshake()
                        await self._serve_http_conn(Buffered(tls), ClientOut(stream=tls), sni, 443, True)
                    except Exception as exc:
                        logfile.debug(f"443 {sni}：{type(exc).__name__}: {exc}", "Tunnel")
                    finally:
                        tls.close()
                else:
                    client = Buffered(PrefillReader(b"", reader))
                    await self._reverse_tcp(client, out, sni or "github.com", 443, initial=first)
            else:
                # 443 上的明文 HTTP
                client = Buffered(PrefillReader(first, reader))
                try:
                    req = parse_request(await asyncio.wait_for(client.read_until(b"\r\n\r\n", config.MAX_HEADER), 15.0))
                    hh = _hdr(req.headers, "host")
                    h = _split_authority("http://" + hh + "/")[0] if hh else "github.com"
                    await self._serve_http_conn(client, out, h, 443, False, first_req=req)
                except Exception:
                    pass
        except Exception as exc:
            logfile.debug(f"handle_443：{type(exc).__name__}: {exc}", "Tunnel")
        finally:
            try:
                writer.close()
            except Exception:
                pass

    # ══════════════ 入口：80（明文 HTTP，会被 hosts 指到 127.0.0.1:80） ══════════════
    async def handle_80(self, reader, writer) -> None:
        out = ClientOut(writer)
        try:
            client = Buffered(reader)
            try:
                head = await asyncio.wait_for(client.read_until(b"\r\n\r\n", config.MAX_HEADER), 15.0)
                req = parse_request(head)
            except Exception:
                return
            hh = _hdr(req.headers, "host")
            if hh:
                h, p = _split_authority("http://" + hh + "/")
            else:
                h, p = "github.com", 80
            if self.settings.get("http_to_https", False):
                port, up_tls = 443, True
            else:
                port, up_tls = (p if p and p != 443 else 80), False
            await self._serve_http_conn(client, out, h, port, up_tls, first_req=req)
        except Exception as exc:
            logfile.debug(f"handle_80：{type(exc).__name__}: {exc}", "HTTP")
        finally:
            try:
                writer.close()
            except Exception:
                pass

    # ══════════════ 入口：9418（git:// 协议） ══════════════
    async def handle_git(self, reader, writer) -> None:
        out = ClientOut(writer)
        try:
            client = Buffered(reader)
            try:
                first = await asyncio.wait_for(client.read(65536), 10.0)
            except Exception:
                return
            if not first:
                return
            # git:// 在 GitHub 上已停用，统一反代到 github.com:443
            await self._reverse_tcp(client, out, "github.com", 443, initial=first)
        except Exception as exc:
            logfile.debug(f"handle_git：{type(exc).__name__}: {exc}", "Git")
        finally:
            try:
                writer.close()
            except Exception:
                pass

    # ══════════════ 入口：38457（HTTP 正向代理 + PAC 分发） ══════════════
    async def handle_proxy(self, reader, writer) -> None:
        out = ClientOut(writer)
        try:
            client = Buffered(reader)
            while True:
                try:
                    head = await asyncio.wait_for(client.read_until(b"\r\n\r\n", config.MAX_HEADER), 65.0)
                    req = parse_request(head)
                except Exception:
                    return
                if req.method == "CONNECT":
                    host, port = _split_authority(req.target)
                    if port == 22:
                        host, port = "ssh.github.com", 443
                    await out.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                    # 之后这条连接完全交给隧道分发（不再回到本循环）
                    await self._dispatch_tunnel(PrefillReader(b"", _BufferedReaderAdapter(client)), writer, out, host, port)
                    return
                # PAC
                if req.target in PAC_PATHS or req.target.endswith("/proxy.pac"):
                    try:
                        body = self.hub.pac_script().encode("utf-8")
                    except Exception:
                        body = b""
                    hdrs = [
                        ("Content-Type", "application/x-ns-proxy-autoconfig"),
                        ("Content-Length", str(len(body))),
                        ("Connection", "close"),
                        ("Cache-Control", "no-store"),
                    ]
                    await out.write(build_head(f"HTTP/1.1 200 OK", hdrs) + body)
                    return
                if not (req.target.startswith("http://") or req.target.startswith("https://")):
                    # 直接访问 127.0.0.1:38457 的其它路径
                    await self._send_error(out, 400, "Orbit 本地代理：请把此地址作为 HTTP 代理使用")
                    return
                host, port = _split_authority(req.target)
                if req.target.startswith("https://"):
                    port, up_tls = 443, True
                else:
                    up_tls = False
                    port = port if req.target.startswith("http://") and ":" in req.target.split("://", 1)[1].split("/", 1)[0] else 80
                req_keep = self._wants_keepalive(req)
                try:
                    body_mode = await self._prepare_request_body(client, out, req)
                except Exception:
                    return
                close_client = await self._exchange_loop(client, out, req, body_mode, host, port, up_tls, req_keep)
                if close_client or not req_keep:
                    return
        except Exception as exc:
            logfile.debug(f"handle_proxy：{type(exc).__name__}: {exc}", "Proxy")
        finally:
            try:
                writer.close()
            except Exception:
                pass

    # ══════════════ 关闭 ══════════════
    def close_all(self) -> None:
        self.pool.clear()


class _BufferedReaderAdapter:
    """把 Buffered 已经预读的字节 + 底层 reader 重新暴露成带 read() 的对象（给 CONNECT 之后的隧道用）。"""

    def __init__(self, buffered: Buffered):
        self.b = buffered

    async def read(self, n: int = 65536) -> bytes:
        return await self.b.read(n)