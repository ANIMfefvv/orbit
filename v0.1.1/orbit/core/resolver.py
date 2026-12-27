"""域名 → IP 缓存（带 TTL），解析失败时沿用旧结果，IP 变化时回调通知引擎清连接池。"""
from __future__ import annotations

import asyncio
import time
from typing import Callable

from . import config, dnsclient, logfile


class Resolver:
    def __init__(self, servers_provider: Callable[[], list[str]], on_change: Callable[[str, str, str], None] | None = None):
        self._servers = servers_provider
        self._on_change = on_change
        self._cache: dict[str, tuple[list[str], float]] = {}
        self._inflight: dict[str, asyncio.Future] = {}

    def set_servers(self, servers: list[str]) -> None:
        self._current = list(servers)

    def _server_list(self) -> list[str]:
        cur = getattr(self, "_current", None)
        if cur:
            return list(cur)
        try:
            return list(self._servers())
        except Exception:
            return list(config.DEFAULT_DNS_SERVERS)

    def set_on_change(self, cb: Callable[[str, str, str], None] | None) -> None:
        self._on_change = cb

    def cached(self, host: str) -> str | None:
        entry = self._cache.get(host.lower().rstrip("."))
        if entry and entry[0]:
            return entry[0][0]
        return None

    def cached_all(self, host: str) -> list[str]:
        entry = self._cache.get(host.lower().rstrip("."))
        return list(entry[0]) if entry else []

    def ttl_left(self, host: str) -> float:
        entry = self._cache.get(host.lower().rstrip("."))
        return max(0.0, entry[1] - time.monotonic()) if entry else 0.0

    def forget(self, host: str | None = None) -> None:
        if host is None:
            self._cache.clear()
        else:
            self._cache.pop(host.lower().rstrip("."), None)

    async def resolve_all(self, host: str, timeout: float | None = None, force: bool = False) -> list[str]:
        host = host.lower().rstrip(".")
        if not host:
            return []
        if dnsclient._is_ip_text(host):
            return [host]
        now = time.monotonic()
        entry = self._cache.get(host)
        if entry and not force and entry[1] > now:
            return list(entry[0])
        fut = self._inflight.get(host)
        if fut is not None:
            try:
                return list(await asyncio.shield(fut))
            except Exception:
                return list(entry[0]) if entry else []
        fut = asyncio.get_running_loop().create_future()
        self._inflight[host] = fut
        result: list[str] = []
        try:
            t = float(timeout if timeout is not None else config.DNS_RESOLVE_TIMEOUT)
            ips, ttl, ms = await dnsclient.resolve_a_all(host, self._server_list(), t)
            if ips:
                ttl_v = int(ttl) if ttl else 300
                ttl_v = int(max(config.DNS_TTL_MIN, min(ttl_v, config.DNS_TTL_MAX)))
                self._cache[host] = (list(ips), time.monotonic() + ttl_v)
                result = list(ips)
                old_first = entry[0][0] if entry and entry[0] else ""
                if old_first and old_first != ips[0] and self._on_change:
                    try:
                        self._on_change(host, old_first, ips[0])
                    except Exception:
                        pass
                logfile.debug(f"解析 {host} → {', '.join(ips)}（{ms:.0f}ms，TTL {ttl_v}s）", "DNS")
        except Exception as exc:
            logfile.debug(f"解析 {host} 失败：{exc}", "DNS")
            result = []
        finally:
            if not result and entry:
                result = list(entry[0])  # 解析失败沿用旧结果
            if not fut.done():
                fut.set_result(result)
            self._inflight.pop(host, None)
        return result

    async def resolve(self, host: str, timeout: float | None = None, force: bool = False) -> str | None:
        ips = await self.resolve_all(host, timeout, force)
        return ips[0] if ips else None

    def snapshot(self) -> dict[str, dict]:
        now = time.monotonic()
        return {
            h: {"ips": list(ips), "ttl_left": round(max(0.0, exp - now), 1)}
            for h, (ips, exp) in sorted(self._cache.items())
        }