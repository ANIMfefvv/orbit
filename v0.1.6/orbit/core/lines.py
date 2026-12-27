"""线路：自动 CDN IP + 自定义 IP/域名/SOCKS5/HTTP 代理；按 TCP + TLS + 成功率加权打分排序。"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import ssl
import time
import urllib.request
from dataclasses import dataclass, field

from . import config, dnsclient, logfile
from . import settings as settings_mod
from .settings import new_line_id

LINE_KINDS = ("ip", "domain", "socks", "http")
DEFAULT_MAX_LATENCY_MS = 150.0  # 线路可用延迟上限（毫秒）；超过即视为「过慢」，不参与自动加速
# 自动发现来源域名：覆盖网页、API、下载、静态资源、包仓库等 GitHub 各条 CDN 线路
AUTO_SOURCES = (
    "github.com",
    "api.github.com",
    "codeload.github.com",
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github.githubassets.com",
    "avatars.githubusercontent.com",
    "camo.githubusercontent.com",
    "gist.github.com",
    "gist.githubusercontent.com",
    "user-images.githubusercontent.com",
    "private-user-images.githubusercontent.com",
    "media.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "github-registry-files.githubusercontent.com",
    "pkg-containers.githubusercontent.com",
    "favicons.githubusercontent.com",
)
# 除用户配置的 DNS 外，自动发现额外并行询问的公共 DoH（结果取并集，覆盖不同运营商 / 地区的 CDN 边缘）
DISCOVERY_EXTRA_DNS = (
    "https://doh.pub/dns-query",
    "https://dns.alidns.com/dns-query",
    "https://dns.google/dns-query",
    "https://cloudflare-dns.com/dns-query",
)
MAX_AUTO_LINES = 24
MAX_DISCOVERY_CANDIDATES = 60
PROBE_SNI = "www.github.com"

# 深度搜索：GitHub 官方 meta 入口池（api.github.com/meta 公布的全部 IPv4 网段，按网段抽样）
DEEP_META_URL = "https://api.github.com/meta"
DEEP_KEYS = (
    ("shared_ingress", "github.com"),
    ("api", "api.github.com"),
    ("web", "github.com"),
    ("hooks", "github.com"),
)
DEEP_MAX_CANDIDATES = 170
DEEP_TIMEOUT = 2.5
DEEP_CONCURRENCY = 40
DEEP_MIN_KEEP_MS = 1200.0
DEEP_POOL_SIZE = 12
DEEP_POOL_TTL = 12 * 3600.0


@dataclass
class Line:
    id: str
    name: str
    kind: str = "ip"  # ip | domain | socks | http
    host: str = ""
    port: int = 443
    note: str = ""
    enabled: bool = True
    auto: bool = False
    # 运行时测速结果（不写入配置）
    tcp_ms: float | None = None
    tls_ms: float | None = None
    total_ms: float | None = None
    tls_ok: bool = False
    score: float = 0.0
    ok_count: int = 0
    fail_count: int = 0
    consec_fail: int = 0
    last_tested: float = 0.0
    last_ok: float = 0.0
    last_ms: float | None = None
    latency: float | None = None
    cooldown_until: float = 0.0
    last_ip: str = ""
    # 该线路适用的域名（自动线路：解析来源域名；自定义线路为空 = 通用）
    domains: list = field(default_factory=list)

    @property
    def ok_rate(self) -> float:
        total = self.ok_count + self.fail_count
        return (self.ok_count / total) if total > 0 else 0.0

    def record(self, ok: bool, ms: float | None, cooldown: float = config.FAILURE_COOLDOWN) -> None:
        """运行期真实请求结果：更新延迟 EWMA、分数与冷却时间。"""
        now = time.time()
        self.last_tested = now
        if ok:
            self.ok_count += 1
            self.consec_fail = 0
            self.cooldown_until = 0.0
            self.last_ok = now
            if ms and ms > 0:
                self.last_ms = ms
                self.latency = ms if self.latency is None else (self.latency * 0.7 + ms * 0.3)
                if self.kind in ("socks", "http", "ip", "domain"):
                    base = (self.latency + 35.0)
                    self.score = 1000.0 / base * (0.55 + 0.45 * self.ok_rate)
            return
        self.fail_count += 1
        self.consec_fail += 1
        if self.consec_fail >= 2:
            back = min(cooldown * (2 ** (self.consec_fail - 2)), config.FAILURE_COOLDOWN_MAX)
            self.cooldown_until = now + back
            self.score *= 0.3
        else:
            self.score *= 0.75

    @property
    def effective_score(self) -> float:
        if self.last_tested == 0:
            return 0.6  # 未测速：排在测通线路之后、系统 DNS 之前
        return self.score if self.score > 0 else 0.05

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "host": self.host,
            "port": int(self.port),
            "note": self.note,
            "enabled": bool(self.enabled),
        }

    @classmethod
    def from_dict(cls, d: dict, auto: bool = False) -> "Line":
        kind = str(d.get("kind") or "ip")
        if kind not in LINE_KINDS:
            kind = "ip"
        try:
            port = int(d.get("port") or (443 if kind in ("ip", "domain") else 0))
        except (TypeError, ValueError):
            port = 443
        if kind in ("ip", "domain") and not port:
            port = 443
        return cls(
            id=str(d.get("id") or new_line_id()),
            name=str(d.get("name") or d.get("host") or "未命名线路"),
            kind=kind,
            host=str(d.get("host") or "").strip(),
            port=port,
            note=str(d.get("note") or ""),
            enabled=bool(d.get("enabled", True)),
            auto=auto,
        )

    # 展示用
    def address(self) -> str:
        if self.kind == "domain" and self.last_ip:
            return f"{self.host} → {self.last_ip}:{self.port}"
        return f"{self.host}:{self.port}"

    def status_text(self) -> str:
        if self.last_tested == 0:
            return "未测速"
        if self.score <= 0 or self.tcp_ms is None and self.last_ms is None:
            return "不可用"
        ms = self.total_ms if self.total_ms is not None else (self.last_ms if self.last_ms is not None else self.tcp_ms)
        if ms is None:
            return "可用"
        if self.tls_ok or self.kind in ("socks", "http"):
            return f"{ms:.0f} ms"
        return f"{ms:.0f} ms（无 TLS）"


# ────────────────────────────── 延迟门槛 ──────────────────────────────
def line_latency_ms(line: Line) -> float | None:
    """线路当前用于展示与门槛判断的延迟（总耗时，毫秒）；未测速返回 None。"""
    if line.last_tested == 0:
        return None
    return line.total_ms if line.total_ms is not None else (line.last_ms if line.last_ms is not None else line.tcp_ms)


def line_alive(line: Line) -> bool:
    """线路是否「活着」（不看延迟上限）：已启用、测速成功、TLS 正常（代理类除外）、未在冷却中。

    v0.1.6：延迟超过上限的线路只是「不达标（较慢）」，仍然可用作备选兜底，不再直接丢弃。
    """
    if not line.enabled or not line.host:
        return False
    if line.last_tested == 0 or line.score <= 0:
        return False
    if line.kind in ("ip", "domain") and not line.tls_ok:
        return False
    if line.cooldown_until > time.time():
        return False
    return line_latency_ms(line) is not None


def line_usable(line: Line, limit_ms: float = DEFAULT_MAX_LATENCY_MS) -> bool:
    """是否达标（优先参与自动加速）：线路活着，且延迟不超过上限。"""
    if not line_alive(line):
        return False
    ms = line_latency_ms(line)
    return ms is not None and ms <= limit_ms


def line_too_slow(line: Line, limit_ms: float = DEFAULT_MAX_LATENCY_MS) -> bool:
    """测速成功但超过延迟上限 → 「过慢」。"""
    if line.last_tested == 0 or line.score <= 0:
        return False
    ms = line_latency_ms(line)
    return ms is not None and ms > limit_ms


# ────────────────────────────── 打分 ──────────────────────────────
def compute_score(line: Line) -> float:
    if line.tcp_ms is None:
        return 0.0
    ok_rate = line.ok_count / max(1, line.ok_count + line.fail_count)
    if line.kind in ("socks", "http"):
        return 1000.0 / (line.tcp_ms + 40.0) * (0.6 + 0.4 * ok_rate)
    if not line.tls_ok:
        return 0.0
    tls = line.tls_ms if line.tls_ms is not None else line.tcp_ms
    total = line.tcp_ms + max(tls, 1.0)
    return 1000.0 / (total + 30.0) * (0.55 + 0.45 * ok_rate)


# ────────────────────────────── 测速 ──────────────────────────────
async def measure_line(line: Line, sni: str = PROBE_SNI, timeout: float = config.SPEED_CONNECT_TIMEOUT) -> Line:
    """对单条线路做 TCP（+TLS，443 端口且非代理）测速并写入结果。"""
    line.last_tested = time.time()
    line.tcp_ms = line.tls_ms = line.total_ms = None
    line.tls_ok = False
    line.score = 0.0
    if line.domains:
        sni = line.domains[0]
        # 与运行时上游握手策略保持一致：github.com 不带 SNI（带 SNI 可能被阻断，测速会误判为不可用）
        _rule = config.DOMAIN_RULES.get(sni)
        if _rule is not None:
            if _rule.tls_sni is False:
                sni = None
            elif isinstance(_rule.tls_sni, str) and _rule.tls_sni:
                sni = _rule.tls_sni
    t0 = time.monotonic()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(line.host, line.port, limit=65536), timeout)
    except Exception:
        line.fail_count += 1
        line.consec_fail += 1
        return line
    tcp_ms = (time.monotonic() - t0) * 1000.0
    line.tcp_ms = tcp_ms
    try:
        if line.kind in ("ip", "domain") and line.port == 443:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            try:
                ctx.set_alpn_protocols(["http/1.1"])
            except Exception:
                pass
            try:
                await asyncio.wait_for(
                    writer.start_tls(ctx, server_hostname=sni, ssl_handshake_timeout=timeout), timeout + 0.5
                )
                line.tls_ok = True
                line.tls_ms = max((time.monotonic() - t0) * 1000.0 - tcp_ms, 0.1)
            except Exception:
                line.tls_ok = False
                line.tls_ms = None
        else:
            line.tls_ok = True
            line.tls_ms = 0.0
    finally:
        try:
            writer.close()
        except Exception:
            pass
    line.total_ms = max((time.monotonic() - t0) * 1000.0, tcp_ms)
    line.score = compute_score(line)
    if line.score > 0:
        line.ok_count += 1
        line.consec_fail = 0
        line.cooldown_until = 0.0
        line.last_ok = time.time()
        line.last_ms = line.total_ms
        line.latency = line.total_ms
    else:
        line.fail_count += 1
        line.consec_fail += 1
    return line


async def measure_many(lines: list[Line], concurrency: int = config.MEASURE_CONCURRENCY, sni: str = PROBE_SNI, timeout: float = config.SPEED_CONNECT_TIMEOUT, progress=None) -> None:
    if not lines:
        return
    sem = asyncio.Semaphore(max(1, int(concurrency)))

    async def one(ln: Line):
        async with sem:
            try:
                await measure_line(ln, sni, timeout)
            except Exception as exc:
                logfile.debug(f"测速 {ln.name} 出错：{exc}", "Lines")
            if progress is not None:
                try:
                    progress(ln)
                except Exception:
                    pass

    await asyncio.gather(*[one(ln) for ln in lines])


# ────────────────────────────── 自动发现 CDN IP ──────────────────────────────
async def discover_auto_lines(servers: list[str], timeout: float = config.DNS_RESOLVE_TIMEOUT) -> list[Line]:
    """多 DNS 并集 + 系统 DNS 解析全部来源域名，汇总所有不同的 CDN 边缘 IP 作为候选线路。"""
    resolved = await dnsclient.resolve_a_union(
        list(AUTO_SOURCES),
        servers,
        timeout=timeout,
        extra_servers=list(DISCOVERY_EXTRA_DNS),
    )
    found: dict[str, list[str]] = {}
    for host in AUTO_SOURCES:
        for ip in (resolved.get(host) or [])[:4]:
            lst = found.setdefault(ip, [])
            if host not in lst:
                lst.append(host)
    lines: list[Line] = []
    for ip, hosts in list(found.items())[:MAX_DISCOVERY_CANDIDATES]:
        primary = hosts[0]
        label = primary if len(hosts) == 1 else f"{primary} 等 {len(hosts)} 个域名"
        lines.append(
            Line(
                id=f"auto:{ip}",
                name=f"自动 · {label}",
                kind="ip",
                host=ip,
                port=443,
                note="解析自 " + "、".join(hosts[:3]),
                auto=True,
                domains=list(hosts),
            )
        )
    if lines:
        logfile.info(f"自动发现 {len(lines)} 个候选 CDN 地址（多 DNS 并集 + 系统解析）", "Lines")
    else:
        logfile.warn("自动发现 CDN 地址失败，将使用自定义线路 / 系统 DNS", "Lines")
    return lines


# ────────────────────────────── 深度搜索（GitHub 官方入口池） ──────────────────────────────
def _fetch_meta_sync(timeout: float = 4.0) -> dict:
    req = urllib.request.Request(DEEP_META_URL, headers={"User-Agent": f"Orbit/{config.VERSION}"})
    # 显式绕过系统代理：避免在「系统代理」模式下请求绕回 Orbit 自己的本地代理，既直连又无递归
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _sample_cidr_ips(cidr: str) -> list[str]:
    """从一个 IPv4 网段里抽样代表 IP：小网段取 1 个，大网段取开头几个与中点。"""
    try:
        net = ipaddress.IPv4Network(cidr, strict=False)
    except Exception:
        return []
    if net.num_addresses <= 2:
        return [str(net.network_address)]
    hosts = list(net.hosts())
    if not hosts:
        return []
    if len(hosts) <= 16:
        return [str(hosts[0])]
    idxs = sorted({0, 1, 2, max(0, len(hosts) // 2)})
    return [str(hosts[i]) for i in idxs]


def meta_candidates(data: dict) -> list[tuple[str, str]]:
    """把 GitHub meta 里公布的网段整理成 (ip, 对应域名) 候选，按 shared_ingress → api → web → hooks 优先。"""
    out: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for key, host in DEEP_KEYS:
        raw = data.get(key) if isinstance(data, dict) else None
        if not isinstance(raw, list):
            continue
        for cidr in raw:
            if not isinstance(cidr, str) or ":" in cidr or "/" not in cidr:
                continue
            for ip in _sample_cidr_ips(cidr):
                pair = (ip, host)
                if pair in seen:
                    continue
                seen.add(pair)
                out.append(pair)
                if len(out) >= DEEP_MAX_CANDIDATES:
                    return out
    return out


async def deep_scan(timeout: float = DEEP_TIMEOUT, concurrency: int = DEEP_CONCURRENCY) -> list[Line]:
    """读取 GitHub 官方 meta 入口池，抽样测速，返回最快的若干条线路（最多 DEEP_POOL_SIZE 条）。"""
    try:
        data = await asyncio.wait_for(asyncio.to_thread(_fetch_meta_sync, 4.0), 5.0)
    except Exception as exc:
        logfile.debug(f"深度搜索：读取 GitHub 入口列表失败（{exc}）", "Lines")
        return []
    pairs = meta_candidates(data)
    if not pairs:
        return []
    lines = [
        Line(
            id=f"deep:{ip}:{host}",
            name=f"自动 · {host}",
            kind="ip",
            host=ip,
            port=443,
            note=f"GitHub 官方入口 · {host}",
            auto=True,
            domains=[host],
        )
        for ip, host in pairs
    ]
    await measure_many(lines, concurrency=concurrency, timeout=timeout)
    ok = [ln for ln in lines if ln.tls_ok and (line_latency_ms(ln) or 9e9) <= DEEP_MIN_KEEP_MS]
    ok.sort(key=lambda ln: ln.score, reverse=True)
    out = ok[:DEEP_POOL_SIZE]
    if out:
        logfile.info(
            f"深度搜索：探测 {len(lines)} 个 GitHub 官方入口，{len(ok)} 个可用，最快 {line_latency_ms(out[0]):.0f} ms（{out[0].host}）",
            "Lines",
        )
    else:
        logfile.info(f"深度搜索：探测 {len(lines)} 个 GitHub 官方入口，暂无可用", "Lines")
    return out


# ────────────────────────────── 线路表 ──────────────────────────────
class LineStore:
    def __init__(self, settings):
        self.settings = settings
        self.custom: list[Line] = []
        self.auto: list[Line] = []
        self.deep_pool: list[Line] = []
        self.last_refresh: float = 0.0
        self._lock = asyncio.Lock()
        self.load()
        self.deep_pool = self._load_pool()
        if self.deep_pool:
            # 启动即可看到上次深度搜索留下的快速官方入口（随后会被重新测速）
            self.auto = list(self.deep_pool)

    # 深度搜索池持久化 ─────
    def _load_pool(self) -> list[Line]:
        path = config.LINE_POOL_FILE
        try:
            if not path.exists():
                return []
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return []
            saved_at = float(data.get("saved_at") or 0)
            if time.time() - saved_at > DEEP_POOL_TTL:
                return []
            out: list[Line] = []
            for d in data.get("lines") or []:
                if not isinstance(d, dict) or not d.get("host"):
                    continue
                ln = Line(
                    id=str(d.get("id") or f"deep:{d.get('host')}"),
                    name=str(d.get("name") or "自动线路"),
                    kind="ip",
                    host=str(d.get("host") or ""),
                    port=443,
                    note=str(d.get("note") or "GitHub 官方入口"),
                    auto=True,
                    domains=list(d.get("domains") or []),
                )
                for attr in ("tcp_ms", "tls_ms", "total_ms", "score", "last_ms", "latency"):
                    val = d.get(attr)
                    if isinstance(val, (int, float)):
                        setattr(ln, attr, float(val))
                for attr in ("ok_count", "fail_count"):
                    val = d.get(attr)
                    if isinstance(val, int):
                        setattr(ln, attr, val)
                for attr in ("last_tested", "last_ok"):
                    val = d.get(attr)
                    if isinstance(val, (int, float)):
                        setattr(ln, attr, float(val))
                ln.tls_ok = bool(d.get("tls_ok", False))
                if ln.id.startswith("deep:") and ln.host:
                    out.append(ln)
            out.sort(key=lambda l: l.effective_score, reverse=True)
            return out[:DEEP_POOL_SIZE]
        except Exception:
            return []

    def _save_pool(self, lines: list[Line]) -> None:
        try:
            path = config.LINE_POOL_FILE
            path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "version": 1,
                "saved_at": time.time(),
                "lines": [
                    {
                        "id": ln.id,
                        "name": ln.name,
                        "host": ln.host,
                        "note": ln.note,
                        "domains": list(ln.domains),
                        "tls_ok": bool(ln.tls_ok),
                        "score": ln.score,
                        "total_ms": ln.total_ms,
                        "tcp_ms": ln.tcp_ms,
                        "tls_ms": ln.tls_ms,
                        "last_ms": ln.last_ms,
                        "latency": ln.latency,
                        "ok_count": ln.ok_count,
                        "fail_count": ln.fail_count,
                        "last_tested": ln.last_tested,
                        "last_ok": ln.last_ok,
                    }
                    for ln in lines
                ],
            }
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            logfile.debug(f"保存深度线路池失败：{exc}", "Lines")

    def _prune_auto(self, lines: list[Line]) -> list[Line]:
        limit = self.limit_ms()

        def key(ln: Line):
            ms = line_latency_ms(ln)
            return (line_usable(ln, limit), bool(ln.tls_ok), ln.effective_score, -(ms if ms is not None else 1e9))

        return sorted(lines, key=key, reverse=True)[:MAX_AUTO_LINES]

    def merge_deep(self, lines: list[Line]) -> int:
        """合并一轮深度搜索的结果：只保留最快的若干条进入常驻官方入口池，并加入当前线路表。"""
        if not lines:
            return 0
        by_id = {ln.id: ln for ln in self.deep_pool}
        for ln in lines:
            by_id[ln.id] = ln
        pool = sorted(by_id.values(), key=lambda l: l.effective_score, reverse=True)[:DEEP_POOL_SIZE]
        self.deep_pool = pool
        self._save_pool(pool)
        quick = [ln for ln in self.auto if not ln.id.startswith("deep:")]
        merged = list(quick)
        for d in pool:
            if not any(d.host == q.host and (set(d.domains) & set(q.domains)) for q in quick):
                merged.append(d)
        self.auto = self._prune_auto(merged)
        return len(lines)

    # 持久化 ─────
    def load(self) -> None:
        raw = self.settings.get("custom_lines", []) if self.settings else []
        out: list[Line] = []
        if isinstance(raw, list):
            for d in raw:
                if isinstance(d, dict) and d.get("host"):
                    out.append(Line.from_dict(d, auto=False))
        self.custom = out

    def save(self) -> None:
        if self.settings is None:
            return
        self.settings["custom_lines"] = [ln.to_dict() for ln in self.custom]
        try:
            settings_mod.save(self.settings)
        except Exception as exc:
            logfile.warn(f"保存线路失败：{exc}", "Lines")

    def add_custom(self, name: str, kind: str, host: str, port: int = 443, note: str = "") -> Line:
        kind = kind if kind in LINE_KINDS else "ip"
        host = (host or "").strip()
        name = (name or "").strip() or host
        ln = Line(id=new_line_id(), name=name, kind=kind, host=host, port=int(port or (443 if kind in ("ip", "domain") else 1080)), note=note, enabled=True, auto=False)
        self.custom.append(ln)
        self.save()
        logfile.info(f"新增线路：{ln.name}（{ln.kind} {ln.host}:{ln.port}）", "Lines")
        return ln

    def remove_custom(self, line_id: str) -> bool:
        before = len(self.custom)
        self.custom = [ln for ln in self.custom if ln.id != line_id]
        if len(self.custom) != before:
            self.save()
            return True
        return False

    def set_enabled(self, line_id: str, enabled: bool) -> bool:
        for ln in self.custom + self.auto:
            if ln.id == line_id:
                ln.enabled = bool(enabled)
                if not ln.auto:
                    self.save()
                return True
        return False

    def update_custom(self, line_id: str, name: str | None = None, note: str | None = None) -> bool:
        for ln in self.custom:
            if ln.id == line_id:
                if name is not None and name.strip():
                    ln.name = name.strip()
                if note is not None:
                    ln.note = note
                self.save()
                return True
        return False

    def get(self, line_id: str) -> Line | None:
        for ln in self.custom + self.auto:
            if ln.id == line_id:
                return ln
        return None

    def limit_ms(self) -> float:
        """当前生效的延迟上限（毫秒），来自设置 max_latency_ms，默认 150。"""
        try:
            v = float(self.settings.get("max_latency_ms", DEFAULT_MAX_LATENCY_MS)) if self.settings is not None else DEFAULT_MAX_LATENCY_MS
        except (TypeError, ValueError):
            v = DEFAULT_MAX_LATENCY_MS
        if v <= 0:
            v = DEFAULT_MAX_LATENCY_MS
        return max(20.0, min(2000.0, v))

    def ranked_lines(self) -> list[Line]:
        """启用的线路：达标的在前按分数从高到低，未测速的其次，过慢 / 失败的垫底。"""
        limit = self.limit_ms()
        lines = [ln for ln in self.auto + self.custom if ln.enabled and ln.host]
        lines.sort(key=lambda l: (line_usable(l, limit), l.effective_score), reverse=True)
        return lines

    def qualifying(self) -> list[Line]:
        """达标线路（延迟 ≤ 上限、TLS 正常、未冷却），按分数从高到低——只有它们能参与自动加速。"""
        limit = self.limit_ms()
        out = [ln for ln in self.auto + self.custom if line_usable(ln, limit)]
        out.sort(key=lambda l: l.effective_score, reverse=True)
        return out

    def all_lines(self) -> list[Line]:
        return list(self.auto) + list(self.custom)

    def alive(self) -> list[Line]:
        """存活线路（不设延迟上限，含「过慢」的），按分数从高到低——供备选兜底与跨域名借用。"""
        out = [ln for ln in self.auto + self.custom if line_alive(ln)]
        out.sort(key=lambda l: l.effective_score, reverse=True)
        return out

    def best(self) -> Line | None:
        """当前最优的达标线路；没有达标线路时返回 None。"""
        qs = self.qualifying()
        return qs[0] if qs else None

    def fallback_best(self) -> Line | None:
        """没有达标线路时的「备选线路」：仍存活但超过延迟上限的最优一条；没有则 None。"""
        limit = self.limit_ms()
        for ln in self.alive():
            if line_latency_ms(ln) is not None and line_latency_ms(ln) > limit:
                return ln
        return None

    # 刷新：发现 + 测速 ─────
    async def refresh(self, servers: list[str], concurrency: int = config.MEASURE_CONCURRENCY, timeout: float = config.SPEED_CONNECT_TIMEOUT, sni: str = PROBE_SNI, discover: bool = True, progress=None) -> list[Line]:
        async with self._lock:
            if discover:
                try:
                    discovered = await discover_auto_lines(servers)
                except Exception as exc:
                    logfile.warn(f"自动发现 CDN 失败：{exc}", "Lines")
                    discovered = []
                old = {ln.id: ln for ln in self.auto if not ln.id.startswith("deep:")}
                for ln in discovered:
                    prev = old.get(ln.id)
                    if prev is not None:
                        ln.ok_count, ln.fail_count, ln.consec_fail = prev.ok_count, prev.fail_count, prev.consec_fail
                        ln.score, ln.last_tested, ln.last_ms, ln.latency, ln.last_ok = prev.score, prev.last_tested, prev.last_ms, prev.latency, prev.last_ok
                if discovered:
                    deep_keep = [
                        d for d in self.deep_pool if not any(d.host == q.host and (set(d.domains) & set(q.domains)) for q in discovered)
                    ]
                    self.auto = discovered + deep_keep
                elif self.deep_pool:
                    ids = {ln.id for ln in self.auto}
                    self.auto = list(self.auto) + [d for d in self.deep_pool if d.id not in ids]
            # 域名型自定义线路先解析出 IP
            for ln in self.custom:
                if ln.kind == "domain" and ln.host:
                    try:
                        ip, _ttl, _ms = await dnsclient.resolve_a(ln.host, servers, timeout)
                        if ip:
                            ln.last_ip = ip
                    except Exception:
                        pass
            targets = self.all_lines()
            await measure_many(targets, concurrency, sni, timeout, progress=progress)
            if self.deep_pool:
                self._save_pool(self.deep_pool)
            if self.auto:
                self.auto = self._prune_auto(self.auto)
            self.last_refresh = time.time()
            limit = self.limit_ms()
            ranked = self.ranked_lines()
            qs = self.qualifying()
            if ranked:
                b = ranked[0]
                logfile.info(
                    f"线路测速完成：{len(targets)} 条，达标（≤{limit:.0f} ms）{len(qs)} 条，最快「{b.name}」{b.status_text()}",
                    "Lines",
                )
            return qs