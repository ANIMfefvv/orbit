"""DNS 解析客户端：DoH(JSON) / DoT / 明文 UDP，带引导 IP，多个服务器同时赛跑取最快成功的结果。"""
from __future__ import annotations

import asyncio
import base64
import json
import random
import socket
import ssl
import struct
import time
from urllib.parse import urlparse

from . import config, logfile


# ────────────────────────────── DNS 报文工具 ──────────────────────────────
def _build_query(qname: str, qtype: int = 1) -> tuple[int, bytes]:
    qid = random.randint(0, 65535)
    header = struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    q = b"".join(bytes([len(p)]) + p.encode("ascii") for p in qname.rstrip(".").split(".") if p) + b"\x00"
    return qid, header + q + struct.pack("!HH", qtype, 1)


def _parse_name(data: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    end: int | None = None
    count = 0
    while offset < len(data) and count < 128:
        count += 1
        ln = data[offset]
        if ln == 0:
            offset += 1
            if end is None:
                end = offset
            break
        if ln & 0xC0 == 0xC0:
            if end is None:
                end = offset + 2
            offset = ((ln & 0x3F) << 8) | data[offset + 1]
            continue
        offset += 1
        labels.append(data[offset : offset + ln].decode("ascii", "replace"))
        offset += ln
    if end is None:
        end = offset
    return ".".join(labels), end


def parse_response(data: bytes, qid: int | None = None) -> tuple[list[str], int | None]:
    """解析 DNS 应答报文，返回 (A 记录 IP 列表, 最小 TTL)。"""
    if len(data) < 12:
        return [], None
    rid, flags, qd, an, _ns, _ar = struct.unpack("!HHHHHH", data[:12])
    if qid is not None and rid != qid:
        return [], None
    if (flags & 0xF) != 0:  # NXDOMAIN / SERVFAIL 等
        return [], None
    off = 12
    try:
        for _ in range(qd):
            _, off = _parse_name(data, off)
            off += 4
        ips: list[str] = []
        ttl_min: int | None = None
        for _ in range(an):
            _, off = _parse_name(data, off)
            typ, _cls, ttl, rdlen = struct.unpack("!HHIH", data[off : off + 10])
            off += 10
            if typ == 1 and rdlen == 4:
                ips.append(socket.inet_ntoa(data[off : off + 4]))
                ttl_min = ttl if ttl_min is None else min(ttl_min, ttl)
            off += rdlen
        return ips, ttl_min
    except (struct.error, IndexError):
        return [], None


# ────────────────────────────── 服务器地址解析 ──────────────────────────────
def normalize_server(server: str) -> tuple[str, str, str]:
    """把配置里的一条 DNS 服务器整理为 (类型, 主机, 路径)。

    类型：udp（IP 明文 53）/ doh（主机名，HTTPS）/ dot（主机名:853）。
    """
    s = server.strip()
    if s.startswith("https://") or s.startswith("http://"):
        u = urlparse(s)
        host = (u.hostname or "").lower()
        path = u.path or "/dns-query"
        if u.query:
            path = path + "?" + u.query
        return "doh", host, path
    if s.endswith(":853"):
        return "dot", s[:-4], "/dns-query"
    try:
        socket.inet_aton(s) if s.count(".") == 3 else (_ for _ in ()).throw(ValueError())
        # IPv4 字面量 → 明文 UDP
        return "udp", s, ""
    except (OSError, ValueError):
        pass
    try:
        import ipaddress

        ipaddress.ip_address(s)  # IPv6 字面量也走明文
        return "udp", s, ""
    except ValueError:
        pass
    return "doh", s.lower(), "/dns-query"


def _is_ip_text(s: str) -> bool:
    try:
        import ipaddress

        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


# ────────────────────────────── 明文 UDP ──────────────────────────────
def _udp_query_sync(server: str, query: bytes, timeout: float) -> bytes:
    family = socket.AF_INET6 if ":" in server else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(query, (server, 53))
        data, _ = sock.recvfrom(4096)
        return data


async def plain_query(server: str, qname: str, timeout: float = 3.0) -> tuple[list[str], int | None]:
    qid, query = _build_query(qname)
    data = await asyncio.wait_for(asyncio.to_thread(_udp_query_sync, server, query, timeout), timeout + 0.5)
    return parse_response(data, qid)


# ────────────────────────────── DoH（JSON API） ──────────────────────────────
def _doh_bootstrap_ips(server: str) -> list[str]:
    return list(config.DOH_BOOTSTRAP.get(server.lower(), []))


async def _doh_once(ip: str, server: str, path: str, qname: str, timeout: float) -> tuple[list[str], int | None]:
    sep = "&" if "?" in path else "?"
    query_path = f"{path}{sep}name={qname}&type=A"
    ctx = ssl.create_default_context()
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(ip, 443, ssl=ctx, server_hostname=server, limit=65536), timeout
    )
    try:
        req = (
            f"GET {query_path} HTTP/1.1\r\n"
            f"Host: {server}\r\n"
            "Accept: application/dns-json\r\n"
            f"User-Agent: Orbit/{config.VERSION}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii", "ignore")
        writer.write(req)
        await writer.drain()
        raw = bytearray()
        while len(raw) < 131072:
            chunk = await asyncio.wait_for(reader.read(16384), timeout)
            if not chunk:
                break
            raw += chunk
    finally:
        try:
            writer.close()
        except Exception:
            pass
    text = raw.decode("utf-8", "replace")
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        return [], None
    try:
        obj = json.loads(text[start : end + 1])
    except ValueError:
        return [], None
    ips: list[str] = []
    ttl_min: int | None = None
    for ans in obj.get("Answer") or []:
        if isinstance(ans, dict) and ans.get("type") == 1:
            try:
                socket.inet_aton(str(ans.get("data")))
            except OSError:
                continue
            ips.append(str(ans["data"]))
            ttl = ans.get("TTL")
            if isinstance(ttl, (int, float)):
                ttl = int(ttl)
                ttl_min = ttl if ttl_min is None else min(ttl_min, ttl)
    return ips, ttl_min


async def doh_query(server: str, path: str, qname: str, timeout: float = 3.0) -> tuple[list[str], int | None]:
    ips = _doh_bootstrap_ips(server)
    if not ips:
        # 没内置引导 IP 的 DoH 域名：先用明文 DNS 解析它自己
        for plain in config.PLAIN_DNS_SERVERS[:2]:
            try:
                got, _ = await plain_query(plain, server, timeout)
                if got:
                    ips = got
                    break
            except Exception:
                continue
    for ip in ips:
        try:
            return await _doh_once(ip, server, path, qname, timeout)
        except Exception:
            continue
    return [], None


# ────────────────────────────── DoT（853） ──────────────────────────────
async def dot_query(server: str, qname: str, timeout: float = 3.0, server_ip: str | None = None) -> tuple[list[str], int | None]:
    ip = server_ip
    if not ip:
        for plain in config.PLAIN_DNS_SERVERS[:2]:
            try:
                got, _ = await plain_query(plain, server, timeout)
                if got:
                    ip = got[0]
                    break
            except Exception:
                continue
    if not ip:
        return [], None
    qid, query = _build_query(qname)
    ctx = ssl.create_default_context()
    reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, 853, ssl=ctx, server_hostname=server), timeout)
    try:
        writer.write(struct.pack("!H", len(query)) + query)
        await writer.drain()
        head = await asyncio.wait_for(reader.readexactly(2), timeout)
        ln = struct.unpack("!H", head)[0]
        resp = await asyncio.wait_for(reader.readexactly(ln), timeout)
    finally:
        try:
            writer.close()
        except Exception:
            pass
    return parse_response(resp, qid)


# ────────────────────────────── 对外接口 ──────────────────────────────
async def _query_one(server: str, host: str, timeout: float) -> tuple[list[str], int | None]:
    kind, addr, path = normalize_server(server)
    if kind == "udp":
        return await plain_query(addr, host, timeout)
    if kind == "dot":
        return await dot_query(addr, host, timeout)
    return await doh_query(addr, path, host, timeout)


async def resolve_a_all(host: str, servers: list[str] | None, timeout: float = 4.0) -> tuple[list[str], int | None, float]:
    """多服务器并行查询，谁先返回有效 A 记录就用谁。返回 (IP 列表, TTL, 耗时毫秒)。"""
    t0 = time.monotonic()
    host = host.lower().rstrip(".")
    if _is_ip_text(host):
        return [host], 3600, 0.0
    servers = [s for s in (servers or config.DEFAULT_DNS_SERVERS) if s]
    if not servers:
        servers = list(config.DEFAULT_DNS_SERVERS)
    # 去重保序
    seen: set[str] = set()
    uniq: list[str] = []
    for s in servers:
        if s not in seen:
            seen.add(s)
            uniq.append(s)
    tasks: dict[asyncio.Task, str] = {}
    for s in uniq:
        tasks[asyncio.create_task(_query_one(s, host, timeout))] = s
    pending = set(tasks)
    try:
        while pending:
            done, pending = await asyncio.wait(pending, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            if not done:
                break
            for t in done:
                if t.cancelled():
                    continue
                exc = t.exception()
                if exc is not None:
                    continue
                ips, ttl = t.result()
                if ips:
                    return ips, ttl, (time.monotonic() - t0) * 1000
    finally:
        for t in pending:
            t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    return [], None, (time.monotonic() - t0) * 1000


async def _system_ips(host: str, timeout: float = 2.0) -> list[str]:
    """系统 DNS 解析（getaddrinfo），只取 IPv4，去重保序。"""
    def _sync():
        out: list[str] = []
        for info in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM):
            ip = info[4][0]
            if ip not in out:
                out.append(ip)
        return out
    try:
        return await asyncio.wait_for(asyncio.to_thread(_sync), timeout)
    except Exception:
        return []


async def resolve_a_union(
    hosts: list[str],
    servers: list[str] | None = None,
    timeout: float = 4.0,
    extra_servers: list[str] | None = None,
    concurrency_per_server: int = 6,
) -> dict[str, list[str]]:
    """多服务器「并集」解析：每个服务器各自解析全部域名，把所有答案合并去重，并叠加系统 DNS 的结果。

    与 resolve_a_all（谁先返回就只用谁）不同，这里能同时拿到不同 DoH / 运营商解析
    给出的不同 CDN 边缘节点，是扩大线路搜索范围的关键。
    """
    result: dict[str, list[str]] = {}
    seen: dict[str, set[str]] = {}
    for h in hosts:
        key = h.lower().rstrip(".")
        result.setdefault(key, [])
        seen.setdefault(key, set())

    added_count = 0

    def _add(host: str, ip: str) -> None:
        nonlocal added_count
        key = host.lower().rstrip(".")
        if key in result and ip and ip not in seen[key]:
            seen[key].add(ip)
            result[key].append(ip)
            added_count += 1

    merged: list[str] = []
    for s in list(servers or config.DEFAULT_DNS_SERVERS) + list(extra_servers or []):
        s = (s or "").strip()
        if s and s not in merged:
            merged.append(s)

    async def server_all(server: str) -> None:
        sem = asyncio.Semaphore(max(1, int(concurrency_per_server)))

        async def one(host: str):
            async with sem:
                try:
                    ips, _ttl = await asyncio.wait_for(_query_one(server, host, timeout), timeout + 0.5)
                    for ip in ips or []:
                        _add(host, ip)
                except Exception:
                    pass

        await asyncio.gather(*[one(h) for h in hosts], return_exceptions=True)

    async def system_all() -> None:
        async def one(host: str):
            for ip in await _system_ips(host):
                _add(host, ip)

        await asyncio.gather(*[one(h) for h in hosts], return_exceptions=True)

    tasks: set[asyncio.Task] = {asyncio.create_task(server_all(s)) for s in merged}
    tasks.add(asyncio.create_task(system_all()))
    # 不再傻等不可达的 DNS 服务器：只要有服务器返回过结果，并且连续 0.9 秒没有新答案，就收工
    start = time.monotonic()
    try:
        for _ in range(40):
            if not tasks:
                break
            done, tasks = await asyncio.wait(tasks, timeout=0.9, return_when=asyncio.FIRST_COMPLETED)
            if done:
                continue
            if added_count > 0:
                break
            if time.monotonic() - start > timeout + 0.3:
                break
    finally:
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
    return result


async def resolve_a(host: str, servers: list[str] | None = None, timeout: float = 4.0) -> tuple[str | None, int | None, float]:
    ips, ttl, ms = await resolve_a_all(host, servers, timeout)
    return (ips[0] if ips else None), ttl, ms


async def resolve_many(hosts: list[str], servers: list[str] | None = None, timeout: float = 4.0) -> dict[str, list[str]]:
    results = await asyncio.gather(*[resolve_a_all(h, servers, timeout) for h in hosts], return_exceptions=True)
    out: dict[str, list[str]] = {}
    for h, r in zip(hosts, results):
        out[h] = list(r[0]) if isinstance(r, tuple) and r and isinstance(r[0], list) else []
    return out


# 兼容：供外部做 base64 调试（未使用，保留函数避免死代码告警）
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


# 首次导入时把常见 DoH 服务器写入日志（调试级别）
try:
    _sample = [normalize_server(s) for s in config.DEFAULT_DNS_SERVERS]
    logfile.debug(f"DNS 客户端就绪，默认服务器：{_sample}", "DNS")
except Exception:
    pass