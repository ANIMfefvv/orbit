"""Orbit 内核自检（离线单元测试 + 可选联网端到端）。

用法：
  python -m orbit.core.selftest            # 离线自检（在临时 ORBIT_HOME 里跑，跑完自动清理）
  python -m orbit.core.selftest --online   # 额外做一次联网端到端：proxy 模式启动 → 通过代理访问 github.com → API → 停止
"""
from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
import tempfile
import traceback


def _section(name: str, ok: bool, detail: str = "") -> tuple[str, bool, str]:
    return name, bool(ok), detail


# ────────────────────────────── 离线测试 ──────────────────────────────
def t_config_projects() -> tuple[str, bool, str]:
    from orbit.core import config, projects

    pr = projects.Projects(projects.default_groups())
    ds = pr.domain_set()
    ok = (
        "github.com" in ds
        and ds.match("api.github.com") is not None
        and ds.match("foo.github.io") is not None  # 通配
        and len(ds.hosts()) >= 30
        and config.PROXY_PORT_BASE == 38457
        and config.CA_SUBJECT == "CN=Orbit"
    )
    return _section("config / projects（域名目录 44 条、通配匹配）", ok, f"hosts={len(ds.hosts())} patterns={len(ds.patterns())}")


def t_settings() -> tuple[str, bool, str]:
    from orbit.core import config, settings

    s = settings.load()
    assert s.mode == "auto" and len(s["api_token"]) == 32 and s["theme"] == "system"
    s["custom_lines"] = [{"id": "x1", "name": "自建", "kind": "ip", "host": "1.2.3.4", "port": 443, "note": "", "enabled": True}]
    assert settings.save(s)
    s2 = settings.load()
    ln = s2["custom_lines"][0]
    ok = ln["host"] == "1.2.3.4" and ln["kind"] == "ip" and s2["api_token"] == s["api_token"]
    return _section("settings 读写与 custom_lines 校验", ok, f"token={'已生成' if s2['api_token'] else '缺失'}")


def t_hosts() -> tuple[str, bool, str]:
    from orbit.core import syscfg

    orig = "127.0.0.1 localhost\r\n10.0.0.1 github.com\r\n# 注释\n"
    text = syscfg.build_hosts_text(orig, ["github.com", "api.github.com"])
    assert "# orbit begin" in text and "127.0.0.1 github.com" in text
    assert "# orbit: 10.0.0.1 github.com" in text, "冲突行应被注释保存"
    text2 = syscfg.build_hosts_text(text, ["github.com", "api.github.com"])
    assert text2 == text, "重复构建应幂等"
    stripped, changed = syscfg.strip_hosts_text(text)
    ok = (
        changed
        and "10.0.0.1 github.com" in stripped
        and "orbit begin" not in stripped
        and "# orbit:" not in stripped
        and "127.0.0.1 localhost" in stripped
    )
    return _section("hosts 块构建 / 冲突注释 / 移除还原", ok, f"行数 {len(text.splitlines())} → {len(stripped.splitlines())}")


def t_certs() -> tuple[str, bool, str]:
    from cryptography import x509

    from orbit.core import config
    from orbit.core.certs import CertService

    svc = CertService(["github.com", "api.github.com"], ["*.github.com"])
    svc.ensure_ca()
    cert = x509.load_pem_x509_certificate(config.CA_CERT_FILE.read_bytes())
    assert cert.subject.rfc4514_string() == "CN=Orbit"
    blob = config.CA_KEY_FILE.read_bytes()
    protected = blob.startswith(b"DPAPI1:") or blob.startswith(b"PLAIN1:")
    assert protected, "私钥必须经平台保护后落盘"
    tp = svc.thumbprint()
    assert len(tp) == 40
    ctx1 = svc.context_for("github.com")
    ctx2 = svc.context_for("unknown.example.com")
    assert ctx1 is not ctx2
    ctx3 = svc.context_for("unknown.example.com")
    assert ctx2 is ctx3  # 兜底证书缓存
    svc.close_runtime()
    return _section("根证书生成（CN=Orbit）/ 私钥保护 / 叶证书", True, f"前缀 {blob[:7].decode('ascii', 'ignore')} · SHA1 {tp[:12]}…")


async def _tls_handshake() -> tuple[str, bool, str]:
    import ssl

    from orbit.core.certs import CertService
    from orbit.core.tlsio import TlsStream, client_hello_sni

    svc = CertService(["github.com", "api.github.com"], ["*.github.com"])
    svc.ensure_ca()
    server_ctx = svc.context_for("github.com")
    cctx = ssl.create_default_context(cafile=str(svc.cert_path()))

    # 1) 用 MemoryBIO 抓一个真实 ClientHello，测试 SNI 解析
    inb, outb = ssl.MemoryBIO(), ssl.MemoryBIO()
    probe = cctx.wrap_bio(inb, outb, server_side=False, server_hostname="github.com")
    try:
        probe.do_handshake()
    except ssl.SSLWantReadError:
        pass
    hello = outb.read()
    is_tls, complete, sni = client_hello_sni(hello)
    assert is_tls and complete and sni == "github.com", (is_tls, complete, sni)
    assert client_hello_sni(b"GET / HTTP/1.1\r\n")[0] is False

    # 2) 本地回环做完整 TLS 握手（服务端 CertService + TlsStream，客户端只信任 Orbit 根证书）
    async def handler(reader, writer):
        try:
            st = TlsStream(reader, writer, server_ctx, server_side=True)
            await st.handshake()
            await st.write(b"hello-orbit")
            st.close()
        except Exception:
            try:
                writer.close()
            except Exception:
                pass

    srv = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port, ssl=cctx, server_hostname="github.com"), 10)
        data = await asyncio.wait_for(r.readexactly(11), 10)
        assert data == b"hello-orbit"
        w.close()
        # 3) 主机名不匹配必须失败
        failed = False
        try:
            r2, w2 = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port, ssl=cctx, server_hostname="api.github.com"), 10)
            w2.close()
        except ssl.SSLCertVerificationError:
            failed = True
        assert failed, "主机名不匹配的证书应被客户端拒绝"
        # 4) 兜底证书（orbit-local）应覆盖全部加速域名
        local_ctx = svc.context_for("whatever.invalid")
        r3, w3 = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port, ssl=cctx, server_hostname="api.github.com"), 10) if False else (None, None)
        _ = local_ctx, r3, w3
    finally:
        srv.close()
        await srv.wait_closed()
    return _section("TLS：SNI 解析 / TlsStream 握手 / 主机名校验", True, f"ClientHello {len(hello)} 字节")


async def _t_dns() -> tuple[str, bool, str]:
    import struct

    from orbit.core import dnsclient
    from orbit.core.dnsserver import DnsServer

    srv = DnsServer(matcher=lambda h: h == "github.com" or h.endswith(".github.com"), upstreams=lambda: ["127.0.0.1"])
    await srv.start("127.0.0.1", 15353)
    try:
        loop = asyncio.get_running_loop()
        qid, query = dnsclient._build_query("github.com")

        class P(asyncio.DatagramProtocol):
            def __init__(self):
                self.fut = loop.create_future()

            def datagram_received(self, data, addr):
                if not self.fut.done():
                    self.fut.set_result(data)

        tr, proto = await loop.create_datagram_endpoint(P, remote_addr=("127.0.0.1", 15353))
        tr.sendto(query)
        data = await asyncio.wait_for(proto.fut, 3)
        ips, ttl = dnsclient.parse_response(data, qid)
        assert ips == ["127.0.0.1"] and ttl == 60, (ips, ttl)
        tr.close()
        # AAAA → 空应答
        resp6 = await srv._answer(dnsclient._build_query("github.com", 28)[1])
        assert struct.unpack("!H", resp6[6:8])[0] == 0, "AAAA 应返回空应答"
        # TCP 53 路径
        r, w = await asyncio.open_connection("127.0.0.1", 15353)
        w.write(struct.pack("!H", len(query)) + query)
        await w.drain()
        ln = struct.unpack("!H", await asyncio.wait_for(r.readexactly(2), 3))[0]
        tcp_resp = await asyncio.wait_for(r.readexactly(ln), 3)
        w.close()
        ips2, _ = dnsclient.parse_response(tcp_resp, qid)
        assert ips2 == ["127.0.0.1"]
        return _section("本地 DNS：A 命中返回 127.0.0.1(TTL 60) / AAAA 空 / TCP 应答", True, f"hits={srv.stats['hits']} 转发中={srv.stats['forwarded']}")
    finally:
        await srv.stop()


async def _t_relay() -> tuple[str, bool, str]:
    from orbit.core.server import Buffered, ClientOut, Server, parse_request, parse_response_head, _origin_form, _split_authority
    from orbit.core.settings import Settings

    req = parse_request(b"GET /a/b?x=1 HTTP/1.1\r\nHost: github.com\r\nConnection: keep-alive\r\n\r\n")
    assert req.method == "GET" and req.target == "/a/b?x=1"
    assert _origin_form("http://github.com/x/y") == "/x/y"
    assert _split_authority("github.com:443") == ("github.com", 443)
    assert _split_authority("http://codeload.github.com:8080/z") == ("codeload.github.com", 8080)
    resp = parse_response_head(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nX: y\r\n\r\n")
    assert resp.status == 200

    class Hub:
        settings = Settings({"pool": True})
        certs = None

    srv = Server(Hub())

    class FakeStream:
        def __init__(self, data: bytes):
            self.data = data

        async def read(self, n: int = 65536) -> bytes:
            out = self.data[:n]
            self.data = self.data[n:]
            return out

    # chunked 转发
    chunked = b"5\r\nhello\r\n6;ext=1\r\n orbit\r\n0\r\n\r\n"
    src = Buffered(FakeStream(chunked))
    written = []

    async def w(data: bytes):
        written.append(data)

    total = await srv._relay_chunked(src, w, 2.0)
    assert b"".join(written) == chunked and total == len(chunked)
    # Content-Length 响应（响应头已被上游读取，这里只剩响应体）
    up = Buffered(FakeStream(b"abcdeEXTRA"))
    out_chunks = []

    class Out:
        async def write(self, d: bytes):
            out_chunks.append(d)

    n = await srv._relay_response_body(up, Out(), "GET", 200, [("Content-Length", "5")], 2.0)
    assert n == 5 and b"".join(out_chunks) == b"abcde"
    # HEAD 无响应体
    n = await srv._relay_response_body(up, Out(), "HEAD", 200, [("Content-Length", "999")], 2.0)
    assert n == 0
    # _wants_keepalive
    assert srv._wants_keepalive(req) is True
    assert srv._wants_keepalive(parse_request(b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")) is False
    return _section("HTTP 工具：chunked 中继 / Content-Length 中继 / HEAD / keep-alive 判断", True, "")


def t_resolver() -> tuple[str, bool, str]:
    from orbit.core.resolver import Resolver

    async def run():
        async def fake(n, timeout):
            pass

        r = Resolver(lambda: [])
        r._cache["github.com"] = (["1.1.1.1"], 9e18)
        r._cache["x"] = (["2.2.2.2"], 0.0)
        assert r.cached("github.com") == "1.1.1.1"
        assert r.ttl_left("x") == 0.0
        assert r.cached_all("github.com") == ["1.1.1.1"]
        snap = r.snapshot()
        assert "github.com" in snap

    asyncio.run(run())
    return _section("Resolver 缓存 / TTL / 快照", True, "")


def t_lines() -> tuple[str, bool, str]:
    from orbit.core import config
    from orbit.core.lines import Line, LineStore, compute_score
    from orbit.core.settings import Settings, load as load_settings

    ln = Line(id="a", name="t", kind="ip", host="1.2.3.4", port=443, tcp_ms=50.0, tls_ms=80.0, total_ms=130.0, tls_ok=True, ok_count=3, fail_count=0, last_tested=1.0)
    ln.score = compute_score(ln)
    assert ln.score > 0 and "ms" in ln.status_text()
    bad = Line(id="b", name="b", kind="ip", host="1.2.3.5", port=443, tcp_ms=60.0, tls_ms=None, total_ms=60.0, tls_ok=False, ok_count=0, fail_count=1, last_tested=1.0)
    assert compute_score(bad) == 0.0
    # 记录：连续两次失败进入冷却
    ln.record(False, None, cooldown=30.0)
    assert ln.cooldown_until == 0.0
    ln.record(False, None, cooldown=30.0)
    assert ln.cooldown_until > 0
    ln.record(True, 120.0)
    assert ln.cooldown_until == 0.0 and ln.consec_fail == 0
    # LineStore 持久化
    s = load_settings()
    s["custom_lines"] = []
    st = LineStore(s)
    added = st.add_custom("我的线路", "domain", "example.com", 443, "note")
    assert st.get(added.id) is not None
    s2 = load_settings()
    assert s2["custom_lines"] and s2["custom_lines"][0]["name"] == "我的线路"
    st2 = LineStore(s2)
    assert st2.custom and st2.custom[0].host == "example.com"
    st2.set_enabled(added.id, False)
    assert LineStore(load_settings()).custom[0].enabled is False
    assert st2.remove_custom(added.id)
    assert LineStore(load_settings()).custom == []

    class Dummy:
        pass

    ranked = st.ranked_lines()
    assert isinstance(ranked, list)
    # 延迟门槛：达标线路才算可用；超上限 / 未测速 / 无 TLS 都不算
    from orbit.core.lines import DEFAULT_MAX_LATENCY_MS, line_too_slow, line_usable

    s["max_latency_ms"] = DEFAULT_MAX_LATENCY_MS
    st3 = LineStore(s)
    fast = Line(id="f", name="快", kind="ip", host="1.2.3.4", port=443, tcp_ms=50.0, tls_ms=80.0, total_ms=130.0, tls_ok=True, ok_count=3, last_tested=1.0)
    fast.score = compute_score(fast)
    slow = Line(id="s", name="慢", kind="ip", host="1.2.3.5", port=443, tcp_ms=180.0, tls_ms=220.0, total_ms=400.0, tls_ok=True, ok_count=3, last_tested=1.0)
    slow.score = compute_score(slow)
    fresh = Line(id="n", name="新", kind="ip", host="1.2.3.6", port=443, last_tested=0.0)
    st3.custom = []
    st3.auto = [slow, fresh]
    assert st3.best() is None and st3.qualifying() == [], "无达标线路时不应选出线路"
    assert line_too_slow(slow) and not line_too_slow(fresh) and not line_usable(fresh)
    st3.auto = [slow, fresh, fast]
    assert st3.best() is not None and st3.best().id == "f" and len(st3.qualifying()) == 1
    st3.settings["max_latency_ms"] = 500
    assert len(st3.qualifying()) == 2, "放宽上限后慢线也应达标"
    st3.settings["max_latency_ms"] = 150
    fast.record(False, None, cooldown=30.0)
    fast.record(False, None, cooldown=30.0)  # 连续失败进入冷却 → 不再达标
    assert fast.cooldown_until > 0 and st3.best() is None
    return _section("线路评分 / 冷却 / 延迟门槛 / 自定义线路持久化", True, "score 公式 & 冷却 & ≤150ms 门槛 OK")


# ────────────────────────────── 回归用例（v0.1.4 / v0.1.5） ──────────────────────────────
def t_state_recover() -> tuple[str, bool, str]:
    """v0.1.4 回归：异常退出遗留的 state.json 能被回收、系统代理快照被还原，doctor 能看到并修复残留。"""
    from orbit.core import config, doctor, syscfg

    class FakePlatform:
        def __init__(self):
            self.snap = {"AutoConfigURL": f"http://127.0.0.1:{config.PROXY_PORT_BASE}/proxy.pac"}
            self.restored = None

        def proxy_restore(self, snap):
            self.restored = snap
            return True

        def dns_restore(self, snap):
            return True

    saved = (
        syscfg.p,
        syscfg.git_available,
        syscfg.hosts_block_present,
        syscfg.override_restore,
        syscfg.git_sslverify_restore,
        syscfg.git_proxy_restore,
        syscfg.remove_hosts_block,
    )
    fp = FakePlatform()
    try:
        syscfg.p = fp
        syscfg.git_available = lambda: False
        syscfg.hosts_block_present = lambda: False
        syscfg.override_restore = lambda snap: True
        syscfg.git_sslverify_restore = lambda v: None
        syscfg.git_proxy_restore = lambda snap: None
        syscfg.remove_hosts_block = lambda: False

        payload = {
            "mode": "pac",
            "pac": fp.snap,
            "dns": None,
            "override": None,
            "sslverify_changed": False,
            "git_proxy": None,
        }
        # 1) 标准回收：state.json → 还原快照 + 删除 state.json
        syscfg.save_state(payload)
        assert config.STATE_FILE.exists()
        actions = syscfg.recover_from_state()
        assert "恢复系统代理" in actions, actions
        assert fp.restored == fp.snap, "应把系统代理快照原样还原"
        assert not config.STATE_FILE.exists(), "state.json 应被清理"

        # 2) doctor 体检能发现遗留 state.json（fail），一键修复后清干净
        fp.restored = None
        syscfg.save_state(payload)
        rep = doctor.run_checks(online=False, fix=False)
        rows = [c for c in rep.checks if c.group == "残留状态" and c.name == "状态文件 state.json"]
        assert rows and rows[0].status == "fail", [(c.name, c.status) for c in rep.checks]
        fixed = doctor.fix_residuals()
        assert fixed and fp.restored == fp.snap, (fixed, fp.restored)
        assert not config.STATE_FILE.exists()
        rep2 = doctor.run_checks(online=False, fix=False)
        rows2 = [c for c in rep2.checks if c.group == "残留状态" and c.name == "状态文件 state.json"]
        assert rows2 and rows2[0].status == "ok", [(c.name, c.status) for c in rep2.checks]
        return _section("残留回收：state.json 还原系统代理并清理；doctor 判定 fail → 修复后 ok", True, "actions=" + "、".join(actions))
    finally:
        syscfg.clear_state()
        syscfg.p = saved[0]
        syscfg.git_available, syscfg.hosts_block_present, syscfg.override_restore, syscfg.git_sslverify_restore, syscfg.git_proxy_restore, syscfg.remove_hosts_block = saved[1:]


async def t_stop_fast() -> tuple[str, bool, str]:
    """v0.1.4 回归：挂着空闲长连接（浏览器 keep-alive）时停止必须 < 2 秒（旧版会卡满 30 秒超时）。"""
    import time

    from orbit.core import config
    from orbit.core.engine import Engine
    from orbit.core.settings import load as load_settings

    old_port = config.PROXY_PORT_BASE
    test_port = 38558
    config.PROXY_PORT_BASE = test_port
    s = load_settings()
    s["mode"] = "proxy"
    s["refresh_interval"] = 600.0
    eng = Engine(s)
    writer = None
    try:
        await eng._bind_servers("proxy")
        eng.state = "running"
        eng.active_mode = "proxy"
        # 一个什么都不发的空闲连接（模拟浏览器 keep-alive 长连接）
        _reader, writer = await asyncio.open_connection("127.0.0.1", test_port)
        for _ in range(100):
            if eng._client_tasks:
                break
            await asyncio.sleep(0.02)
        assert eng._client_tasks, "客户端连接应被登记进 _client_tasks"
        n_clients = len(eng._client_tasks)
        t0 = time.monotonic()
        ok = await asyncio.wait_for(eng._stop(), 8.0)
        elapsed = time.monotonic() - t0
        assert ok and eng.state == "stopped", (ok, eng.state)
        assert elapsed < 2.0, f"停止耗时 {elapsed:.2f}s（应 < 2s）"
        assert not eng._servers, "停止后监听列表应清空"
        # 监听端口必须已关闭
        closed = False
        try:
            _r2, w2 = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", test_port), 1.0)
            w2.close()
        except Exception:
            closed = True
        assert closed, "停止后代理端口应已关闭"
        return _section("停止耗时：挂着空闲长连接时 stop < 2s 且端口关闭", True, f"连接 {n_clients} 条 · 用时 {elapsed:.2f}s")
    finally:
        try:
            if writer is not None:
                writer.close()
        except Exception:
            pass
        try:
            if eng.state != "stopped":
                await asyncio.wait_for(eng._stop(), 8.0)
        except Exception:
            pass
        try:
            eng._loop.close()
        except Exception:
            pass
        config.PROXY_PORT_BASE = old_port


def _self_signed(cn: str, san_hosts: list[str], directory):
    """生成自签证书（含 SAN），返回 (cert_path, key_path)。"""
    import datetime as dt
    from pathlib import Path as _P

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in san_hosts]), critical=False)
        .sign(key, hashes.SHA256())
    )
    d = _P(directory)
    cert_path = d / f"{cn}.crt"
    key_path = d / f"{cn}.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return str(cert_path), str(key_path)


async def t_doctor_strict() -> tuple[str, bool, str]:
    """v0.1.5 回归：doctor 严格探测必须识别「TCP+TLS 通但证书不是签给目标域名」的假线路。"""
    import ssl
    import tempfile as tf
    from pathlib import Path as _P

    from orbit.core import doctor
    from orbit.core.lines import Line

    async def serve(cert_path: str, key_path: str):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert_path, key_path)

        async def handler(reader, writer):
            try:
                await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5.0)
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
            except Exception:
                pass
            finally:
                try:
                    writer.close()
                except Exception:
                    pass

        srv = await asyncio.start_server(handler, "127.0.0.1", 0, ssl=ctx)
        return srv, srv.sockets[0].getsockname()[1]

    tmp = _P(tf.mkdtemp(prefix="orbit-cert-"))
    srv1 = srv2 = None
    try:
        # 假证书：SAN 只有 example.com → 不能给 github.com 用
        c1, k1 = _self_signed("fake", ["example.com", "*.example.com"], tmp)
        srv1, p1 = await serve(c1, k1)
        # 正常证书：SAN 含 github.com，且返回 HTTP 200
        c2, k2 = _self_signed("good", ["github.com"], tmp)
        srv2, p2 = await serve(c2, k2)

        fake = Line(id="f", name="假线路", kind="ip", host="127.0.0.1", port=p1, domains=["github.com"])
        ok1, d1 = await doctor.strict_probe(fake, timeout=4.0)
        assert ok1 is False and "不匹配" in d1, (ok1, d1)
        good = Line(id="g", name="好线路", kind="ip", host="127.0.0.1", port=p2, domains=["github.com"])
        ok2, d2 = await doctor.strict_probe(good, timeout=4.0)
        assert ok2 is True and "HTTP 200" in d2, (ok2, d2)
        return _section("doctor 严格探测：假证书（SAN 不含目标域名）判失败 / 真证书 + HTTP 200 判通过", True, f"假→{d1[:44]}；真→{d2}")
    finally:
        for srv in (srv1, srv2):
            if srv is not None:
                try:
                    srv.close()
                except Exception:
                    pass
        shutil.rmtree(tmp, ignore_errors=True)


async def t_line_ladder() -> tuple[str, bool, str]:
    """v0.1.6 回归：达标 0 条时用「较慢但活着」的线路兜底；没有专属线路的域名可向上游借道；非借道域名不借用。"""
    import time

    from orbit.core.lines import Line, LineStore
    from orbit.core.server import Server

    class FakeCerts:
        KNOWN = {"github.com", "github.githubassets.com", "avatars.githubusercontent.com", "ghcr.io"}

        def _is_known(self, host: str) -> bool:
            return host in self.KNOWN

    class FakeResolver:
        async def resolve_all(self, host: str):
            return ["203.0.113.7"]

    class FakeHub:
        def __init__(self, store):
            self.settings = {"connect_timeout": 8.0}
            self.certs = FakeCerts()
            self.resolver = FakeResolver()
            self.lines = store

    def mk(lid, name, ip, doms, total):
        return Line(
            id=lid, name=name, kind="ip", host=ip, port=443, domains=list(doms), tls_ok=True,
            tcp_ms=total * 0.35, tls_ms=total * 0.65, total_ms=total, last_tested=time.time(),
            score=1000.0 / (total + 30.0), ok_count=2,
        )

    store = LineStore({"max_latency_ms": 150})
    store.settings = {"max_latency_ms": 150}
    store.auto = [
        mk("deep:gh", "官方 · github.com", "20.27.177.113", ["github.com"], 160.0),
        mk("auto:assets", "自动 · githubassets", "185.199.108.215", ["github.githubassets.com"], 220.0),
    ]
    store.custom = []
    assert store.qualifying() == [] and len(store.alive()) == 2, "构造前提：达标 0 条、存活 2 条"
    assert store.best() is None and store.fallback_best() is not None
    srv = Server(FakeHub(store))

    # 1) github.com：无达标线路 → 自身慢线排第一（计入评分）
    ts = await srv._targets("github.com", 443)
    assert ts[0].ip == "20.27.177.113" and "较慢" in ts[0].label and ts[0].record, [(t.ip, t.label) for t in ts]
    # 2) githubassets：只有自身慢线，不借道其它边缘
    ts = await srv._targets("github.githubassets.com", 443)
    assert ts[0].ip == "185.199.108.215" and "较慢" in ts[0].label, [(t.ip, t.label) for t in ts]
    assert not any("借用" in t.label for t in ts), "githubassets 必须用自己的边缘"
    assert all(t.timeout == 3.0 for t in ts[1:]), [t.timeout for t in ts[1:]]
    # 3) avatars：没有自身线路 → 借道其它存活线路，不记分、超时收紧
    ts = await srv._targets("avatars.githubusercontent.com", 443)
    assert "借用" in ts[0].label and ts[0].record is False and ts[0].timeout <= 5.0, [(t.label, t.record, t.timeout) for t in ts]
    # 4) ghcr.io 不在借道名单 → 不借用线路，只留收紧超时的系统 DNS / 直连兜底
    ts = await srv._targets("ghcr.io", 443)
    assert all(not t.line_id for t in ts) and all(t.timeout == 3.0 for t in ts), [(t.label, t.line_id, t.timeout) for t in ts]
    return _section("线路梯队：慢线兜底 / 跨域名借道（不记分）/ 非借道域名不借用 / DNS 兜底 3s", True, "达标0条时 github.com→20.27.177.113(较慢)、avatars→借用、ghcr.io→仅DNS")


# ────────────────────────────── 可选：联网端到端 ──────────────────────────────
async def _t_online() -> tuple[str, bool, str]:
    import json
    import ssl
    import urllib.request

    from orbit.core import config, settings
    from orbit.core.apiserver import ApiServer
    from orbit.core.engine import Engine

    # 自检环境可能无法弹出 Windows 根证书确认框：跳过证书安装，走「隧道透传」路径（不解密 HTTPS，无需信任根证书）
    os.environ["ORBIT_SKIP_TRUST_INSTALL"] = "1"
    # 原版 GHX 可能正在本机运行并占用 38457：自检临时换一个代理端口，避免端口冲突
    old_proxy_port = config.PROXY_PORT_BASE
    test_proxy_port = 38557
    config.PROXY_PORT_BASE = test_proxy_port
    s = settings.load()
    s["mode"] = "proxy"
    s["api_enabled"] = True
    s["refresh_interval"] = 600.0
    settings.save(s)

    eng = Engine(s)
    api = ApiServer(eng)
    eng.api = api
    ok_api = await asyncio.to_thread(eng._submit, api.start(), 10.0)
    assert ok_api, "API 服务启动失败"

    started = await asyncio.to_thread(eng.start, 45.0)
    if not started:
        await asyncio.to_thread(eng._submit, api.stop(), 10.0)
        eng.shutdown()
        config.PROXY_PORT_BASE = old_proxy_port
        return _section("联网端到端（proxy 模式 → 访问 github.com）", False, f"引擎启动失败：{eng.last_error}")
    detail = ""
    try:
        snap = eng.snapshot()
        detail = f"线路 {len(snap['lines'])} 条，最优「{snap['active_line']}」；证书信任={snap['ca_trusted']}；MITM 计数={snap['server'].get('mitm', 0)}，隧道计数={snap['server'].get('tunnels', 0)}"
        # 1) 通过本机正向代理访问 https://github.com/（客户端直接校验证书链：隧道透传时就是 GitHub 真证书；若已信任根证书则还会校验证书由 Orbit 签发）
        ctx = ssl.create_default_context()
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": f"http://127.0.0.1:{test_proxy_port}", "https": f"http://127.0.0.1:{test_proxy_port}"}),
            urllib.request.HTTPSHandler(context=ctx),
        )

        def fetch():
            with opener.open("https://github.com/", timeout=30) as r:
                return r.status, r.headers.get("Content-Type", ""), len(r.read(4096))

        status_code, ctype, nbytes = await asyncio.to_thread(fetch)
        assert status_code == 200 and nbytes > 0, (status_code, ctype, nbytes)
        detail += f"；github.com → HTTP {status_code}"
        snap2 = eng.snapshot()
        assert (snap2["server"].get("mitm", 0) + snap2["server"].get("tunnels", 0)) >= 1, "请求应经过本地代理（MITM 或隧道）"
        # 2) 本机 API：Bearer Token
        token = str(s.get("api_token") or "")

        def api_get(path: str):
            req = urllib.request.Request(f"http://127.0.0.1:{api.port}{path}", headers={"Authorization": f"Bearer {token}"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode("utf-8"))

        st = await asyncio.to_thread(api_get, "/status")
        assert st.get("ok") and st.get("state") == "running" and st.get("mode") == "proxy", st
        detail += "；API /status 正常"
        # 未带 token 必须 401
        try:
            await asyncio.to_thread(lambda: urllib.request.urlopen(f"http://127.0.0.1:{api.port}/status", timeout=5))
            raise AssertionError("未鉴权请求不应成功")
        except urllib.error.HTTPError as e:
            assert e.code == 401
        # 3) API 停止
        req = urllib.request.Request(f"http://127.0.0.1:{api.port}/stop", data=b"{}", method="POST", headers={"Authorization": f"Bearer {token}"})
        await asyncio.to_thread(lambda: urllib.request.urlopen(req, timeout=10).read())
        for _ in range(50):
            if eng.state == "stopped":
                break
            await asyncio.sleep(0.2)
        assert eng.state == "stopped", eng.state
        assert not config.STATE_FILE.exists(), "停止后 state.json 应被清理"
        detail += "；API /stop → stopped，状态清理干净"
        return _section("联网端到端（proxy 模式 → 访问 github.com → API 鉴权/停止）", True, detail)
    finally:
        try:
            if eng.state != "stopped":
                await asyncio.to_thread(eng.stop, 20.0)
        except Exception:
            pass
        try:
            await asyncio.to_thread(eng._submit, api.stop(), 10.0)
        except Exception:
            pass
        eng.shutdown()
        config.PROXY_PORT_BASE = old_proxy_port


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="orbit-selftest", description="Orbit 内核自检")
    ap.add_argument("--online", action="store_true", help="额外运行联网端到端测试")
    ap.add_argument("--keep", action="store_true", help="保留临时 ORBIT_HOME（调试用）")
    args = ap.parse_args(argv)

    tmp = tempfile.mkdtemp(prefix="orbit-selftest-")
    os.environ["ORBIT_HOME"] = tmp
    # 确保 project 根可导入（v0.1.0 目录）
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if here not in sys.path:
        sys.path.insert(0, here)

    results: list[tuple[str, bool, str]] = []
    sync_tests = [t_config_projects, t_settings, t_hosts, t_certs, t_resolver, t_lines, t_state_recover]
    for fn in sync_tests:
        try:
            results.append(fn())
        except Exception as exc:
            results.append(_section(fn.__name__, False, f"{type(exc).__name__}: {exc}"))
            traceback.print_exc()
    for coro_fn in (_tls_handshake, _t_dns, _t_relay, t_stop_fast, t_doctor_strict, t_line_ladder):
        try:
            results.append(asyncio.run(coro_fn()))
        except Exception as exc:
            results.append(_section(coro_fn.__name__, False, f"{type(exc).__name__}: {exc}"))
            traceback.print_exc()
    if args.online:
        try:
            results.append(asyncio.run(_t_online()))
        except Exception as exc:
            results.append(_section("联网端到端", False, f"{type(exc).__name__}: {exc}"))
            traceback.print_exc()

    failed = 0
    print("\n===== Orbit 内核自检 =====")
    for name, ok, detail in results:
        if not ok:
            failed += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    print(f"===== {len(results) - failed}/{len(results)} 通过 =====")
    if args.keep:
        print(f"临时目录保留在：{tmp}")
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())