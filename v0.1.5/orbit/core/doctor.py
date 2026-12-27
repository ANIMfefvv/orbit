"""Orbit 体检与诊断：

一键检查“环境 / 残留状态 / 证书 / 线路真实性 / 端到端连通性 / 运行记录”，
发现残留的系统设置可以直接修复（fix=True），也可以导出诊断包 zip 方便排查。

命令行：python -m orbit.core.doctor [--offline] [--fix] [--json] [--export]
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import fnmatch
import json
import os
import platform as _pyplatform
import re
import socket
import ssl
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import NameOID

from . import config, settings as settings_mod, syscfg
from .logfile import write as _log  # noqa: F401  (保留导入，便于以后写诊断日志)
from .platform import get_platform

STATUS_LABEL = {"ok": "通过", "warn": "注意", "fail": "失败", "skip": "跳过"}

# 端到端检查的域名与路径（HEAD 请求）
PROBE_HOSTS = (
    ("github.com", "/"),
    ("api.github.com", "/"),
    ("raw.githubusercontent.com", "/"),
    ("codeload.github.com", "/"),
)


# ────────────────────────────── 数据结构 ──────────────────────────────
@dataclass
class Check:
    group: str
    name: str
    status: str = "ok"  # ok | warn | fail | skip
    detail: str = ""
    hint: str = ""


@dataclass
class Report:
    version: str = config.VERSION
    created_at: str = ""
    checks: list[Check] = field(default_factory=list)
    fixed: list[str] = field(default_factory=list)

    def add(self, group: str, name: str, status: str, detail: str = "", hint: str = "") -> None:
        self.checks.append(Check(group=group, name=name, status=status, detail=detail, hint=hint))

    def counts(self) -> dict:
        out = {"ok": 0, "warn": 0, "fail": 0, "skip": 0}
        for c in self.checks:
            out[c.status] = out.get(c.status, 0) + 1
        return out

    def overall(self) -> str:
        """fail > warn > ok（全是 skip 也算 ok）。"""
        cnt = self.counts()
        if cnt.get("fail"):
            return "fail"
        if cnt.get("warn"):
            return "warn"
        return "ok"

    def text(self) -> str:
        cnt = self.counts()
        overall = {
            "ok": "一切正常",
            "warn": f"{cnt['warn']} 项需要注意",
            "fail": f"{cnt['fail']} 项失败需要处理",
        }[self.overall()]
        lines = [
            f"Orbit 轨道 体检报告 · v{self.version}",
            f"生成时间：{self.created_at or dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"结论：{overall}（通过 {cnt['ok']} · 注意 {cnt['warn']} · 失败 {cnt['fail']} · 跳过 {cnt['skip']}）",
        ]
        if self.fixed:
            lines.append("已自动修复：" + "；".join(self.fixed))
        group = None
        for c in self.checks:
            if c.group != group:
                group = c.group
                lines.append("")
                lines.append(f"【{group}】")
            row = f"  [{STATUS_LABEL.get(c.status, c.status)}] {c.name}"
            if c.detail:
                row += f"：{c.detail}"
            lines.append(row)
            if c.hint:
                lines.append(f"          建议：{c.hint}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "created_at": self.created_at,
            "overall": self.overall(),
            "counts": self.counts(),
            "fixed": list(self.fixed),
            "checks": [asdict(c) for c in self.checks],
        }


# ────────────────────────────── 小工具 ──────────────────────────────
def _local_mark() -> str:
    return f"127.0.0.1:{config.PROXY_PORT_BASE}"


def _port_listening(port: int, timeout: float = 0.4) -> bool:
    """本机端口是否已被占用（能连上即占用；Windows 上 SO_REUSEADDR 绑端口不可靠，用连接试探）。"""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _running_info(engine=None) -> tuple[bool, str]:
    """返回 (是否有 Orbit 正在接管系统设置, 说明/模式)。"""
    if engine is not None and getattr(engine, "state", "") in ("running", "starting"):
        return True, str(getattr(engine, "active_mode", "") or "")
    st = syscfg.load_state()
    if st:
        pid = int(st.get("pid") or 0)
        if pid and pid != os.getpid() and syscfg.pid_alive(pid):
            return True, str(st.get("mode") or "")
    return False, ""


def _api_port(engine=None) -> int:
    try:
        if engine is not None and getattr(engine, "settings", None) is not None:
            return int(engine.settings.get("api_port", config.API_PORT_BASE) or config.API_PORT_BASE)
    except Exception:
        pass
    try:
        return int(settings_mod.load().get("api_port", config.API_PORT_BASE) or config.API_PORT_BASE)
    except Exception:
        return config.API_PORT_BASE


# ────────────────────────────── 修复残留 ──────────────────────────────
def fix_residuals(engine=None) -> list[str]:
    """清理“没有 Orbit 在运行”时的残留：state.json 遗留、指向本机代理端口的系统 PAC/代理、
    hosts 域名块、git 全局代理与 sslverify=false。返回已执行的动作描述列表。"""
    actions: list[str] = []
    active, _mode = _running_info(engine)
    if active:
        return actions
    # 1) state.json 遗留 → 走标准恢复流程（还原快照并清掉 state.json）
    try:
        if syscfg.load_state():
            actions.extend(syscfg.recover_from_state())
    except Exception:
        pass
    # 2) 没有 state.json 可对照的“孤儿”系统代理 / PAC 残留
    try:
        p = get_platform()
        snap = p.proxy_snapshot()
        if isinstance(snap, dict) and ("AutoConfigURL" in snap or "ProxyEnable" in snap or "ProxyServer" in snap):
            local = _local_mark()
            new = dict(snap)
            changed = False
            acu = str(snap.get("AutoConfigURL") or "")
            if local in acu:
                new["AutoConfigURL"] = None
                changed = True
            ps = str(snap.get("ProxyServer") or "")
            if ps.startswith(local):
                new["ProxyEnable"] = 0
                new["ProxyServer"] = None
                changed = True
            if changed:
                try:
                    if p.proxy_restore(new):
                        actions.append("清除残留的系统代理 / PAC 设置")
                except Exception:
                    pass
    except Exception:
        pass
    # 3) hosts 残留
    try:
        if syscfg.hosts_block_present() and syscfg.remove_hosts_block():
            actions.append("移除 hosts 中的 Orbit 域名块")
    except Exception:
        pass
    # 4) git 全局配置残留
    try:
        actions.extend(syscfg.git_clean_residue())
    except Exception:
        pass
    return actions


# ────────────────────────────── 各项检查 ──────────────────────────────
def _check_environment(rep: Report, engine) -> None:
    p = get_platform()
    try:
        admin = bool(p.is_admin())
    except Exception:
        admin = False
    rep.add(
        "环境",
        "运行环境",
        "ok",
        f"{_pyplatform.system()} {_pyplatform.release()} · Python {_pyplatform.python_version()} · {'管理员' if admin else '普通用户'}",
    )

    active, active_mode = _running_info(engine)
    local = _local_mark()

    # 系统代理 / PAC 现状
    try:
        snap = p.proxy_snapshot()
    except Exception:
        snap = None
    snap_txt = json.dumps(snap, ensure_ascii=False, default=str) if isinstance(snap, dict) else ""
    if snap_txt and local in snap_txt:
        if active:
            rep.add("环境", "系统代理设置", "ok", f"系统代理 / PAC 指向本机 {local}（加速运行中，正常）")
        else:
            rep.add(
                "环境",
                "系统代理设置",
                "fail",
                f"系统代理 / PAC 仍指向本机 {local}，但加速并未在运行 —— 浏览器会打不开 GitHub",
                "点「一键体检与修复」自动清理；重新打开 Orbit 也会自动回收上次残留",
            )
    elif isinstance(snap, dict) and snap.get("ProxyEnable") == 1 and snap.get("ProxyServer"):
        rep.add(
            "环境",
            "系统代理设置",
            "warn",
            f"检测到其它程序正在使用系统代理：{snap.get('ProxyServer')}（与 Orbit 不冲突，但不要和 system 模式同时开启）",
        )
    else:
        rep.add("环境", "系统代理设置", "ok", "未启用系统代理（正常）")

    # hosts 残留
    try:
        hosts_block = bool(syscfg.hosts_block_present())
    except Exception:
        hosts_block = False
    if hosts_block:
        if active and active_mode == "hosts":
            rep.add("环境", "hosts 文件", "ok", "hosts 含 Orbit 域名块（hosts 模式运行中，正常）")
        else:
            rep.add(
                "环境",
                "hosts 文件",
                "fail",
                "hosts 文件里残留 Orbit 的域名块，但加速并未在运行",
                "点「一键体检与修复」自动移除",
            )
    else:
        rep.add("环境", "hosts 文件", "ok", "无 Orbit 残留")

    # 端口占用
    proxy_busy = _port_listening(config.PROXY_PORT_BASE)
    if proxy_busy:
        if active:
            rep.add("环境", f"端口 {config.PROXY_PORT_BASE}", "ok", "由 Orbit 占用（加速运行中，正常）")
        else:
            rep.add(
                "环境",
                f"端口 {config.PROXY_PORT_BASE}",
                "fail",
                "端口被占用，但当前没有 Orbit 在运行（可能是卡死的旧进程或其它程序）",
                "结束残留的 Orbit.exe 进程后重试；必要时重启电脑",
            )
    else:
        rep.add("环境", f"端口 {config.PROXY_PORT_BASE}", "ok", "空闲（当前未加速）")

    api_port = _api_port(engine)
    api_busy = _port_listening(api_port)
    api_enabled = True
    try:
        s = engine.settings if (engine is not None and engine.settings is not None) else settings_mod.load()
        api_enabled = bool(s.get("api_enabled", True))
    except Exception:
        pass
    if api_busy:
        if active and api_enabled:
            rep.add("环境", f"端口 {api_port}", "ok", "由本机 API 占用（正常）")
        elif not api_enabled:
            rep.add("环境", f"端口 {api_port}", "warn", "端口被占用，但你并未启用本机 API（可能是其它程序）")
        else:
            rep.add("环境", f"端口 {api_port}", "warn", "端口被占用（可能是其它程序，或另一个 Orbit 实例）")
    else:
        rep.add("环境", f"端口 {api_port}", "ok", "空闲")

    # git 全局配置残留
    try:
        res = syscfg.git_residue()
    except Exception:
        res = {"available": False, "proxy": [], "sslverify": None}
    if not res.get("available"):
        rep.add("环境", "git 配置", "skip", "未检测到 git，跳过")
    else:
        bad_proxy = list(res.get("proxy") or [])
        ssl_false = str(res.get("sslverify") or "").lower() == "false"
        if bad_proxy or ssl_false:
            bits = []
            if bad_proxy:
                bits.append(f"{len(bad_proxy)} 项代理仍指向 {local}")
            if ssl_false:
                bits.append("http.sslverify=false 遗留")
            if active:
                rep.add("环境", "git 配置", "ok", "加速运行中，Orbit 正在给 git 配置代理 / sslverify（正常）")
            else:
                rep.add(
                    "环境",
                    "git 配置",
                    "fail",
                    "git 全局配置残留：" + "，".join(bits) + " —— git 操作会卡住或失败",
                    "点「一键体检与修复」自动清理",
                )
        else:
            rep.add("环境", "git 配置", "ok", "无 Orbit 残留")


def _check_state(rep: Report, engine) -> None:
    if rep.fixed:
        rep.add("残留状态", "已自动修复", "ok", "；".join(rep.fixed))
    try:
        st = syscfg.load_state()
    except Exception:
        st = None
    if rep.fixed and not st:
        rep.add("残留状态", "状态文件 state.json", "ok", "已清理")
        return
    if not st:
        rep.add("残留状态", "状态文件 state.json", "ok", "无残留（上次退出是干净的）")
        return
    pid = int(st.get("pid") or 0)
    if engine is not None and getattr(engine, "state", "") in ("running", "starting"):
        rep.add("残留状态", "状态文件 state.json", "ok", "加速运行中，状态文件由当前进程持有（正常）")
    elif pid and pid != os.getpid() and syscfg.pid_alive(pid):
        rep.add(
            "残留状态",
            "状态文件 state.json",
            "warn",
            f"另一个 Orbit 实例（PID {pid}）正在运行，请勿重复启动",
            "如需体检请直接在那个实例里操作",
        )
    else:
        rep.add(
            "残留状态",
            "状态文件 state.json",
            "fail",
            f"发现上次异常退出遗留的 state.json（模式 {st.get('mode', '?')}，PID {pid} 已不在）",
            "运行「一键体检与修复」或重新打开 Orbit 会自动还原系统设置",
        )


def _check_cert(rep: Report) -> None:
    p = get_platform()
    cert_file = config.CA_CERT_FILE
    if not cert_file.exists():
        rep.add("证书", "Orbit 根证书", "skip", "尚未生成（首次启动加速时自动创建）")
        return
    try:
        cert = x509.load_pem_x509_certificate(cert_file.read_bytes())
        not_after = cert.not_valid_after_utc
        days = (not_after - dt.datetime.now(dt.timezone.utc)).days
        thumb = cert.fingerprint(hashes.SHA1()).hex().upper()
        try:
            trusted = bool(p.cert_installed("Orbit", thumb))
        except Exception:
            trusted = False
        if days < 0:
            rep.add(
                "证书",
                "Orbit 根证书",
                "fail",
                f"根证书已过期（{not_after.date()}）",
                "重新启动一次 Orbit 会自动生成新证书，然后需要重新安装信任",
            )
        elif trusted:
            rep.add("证书", "Orbit 根证书", "ok", f"已加入系统受信任根 · 有效期至 {not_after.date()}（剩余 {days} 天）")
        else:
            rep.add(
                "证书",
                "Orbit 根证书",
                "warn",
                f"未加入系统受信任根（有效期至 {not_after.date()}）；当前以隧道透传加速，可正常使用",
                "如需 hosts / DNS 模式或完整 HTTPS 加速，到「设置 → 证书与安全 → 安装根证书」",
            )
    except Exception as exc:
        rep.add("证书", "Orbit 根证书", "warn", f"读取证书失败：{exc}")


# ── 线路：严格探测（证书域名 + 真实 HTTP 响应） ──
def _cert_matches(cert: x509.Certificate, host: str) -> bool:
    host = host.lower().rstrip(".")
    names: list[str] = []
    try:
        ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        names = [str(n).lower() for n in ext.get_values_for_type(x509.DNSName)]
    except x509.ExtensionNotFound:
        names = []
    for n in names:
        if n == host or (n.startswith("*.") and fnmatch.fnmatchcase(host, n)):
            return True
    if not names:
        for attr in cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME):
            if str(attr.value).lower() == host:
                return True
    return False


async def strict_probe(line, timeout: float = 5.0) -> tuple[bool, str]:
    """严格探测一条线路：TLS 证书必须真的签给目标域名，并且能拿到 HTTP 响应（<500）。
    返回 (是否通过, 说明)。"""
    if getattr(line, "kind", "ip") in ("socks", "http"):
        return True, "自定义代理线路（不做严格探测）"
    domains = list(getattr(line, "domains", None) or [])
    host = (domains[0] if domains else "github.com").lower()
    sni: str | None = host
    rule = config.DOMAIN_RULES.get(host)
    if rule is not None:
        if rule.tls_sni is False:
            sni = None
        elif isinstance(rule.tls_sni, str) and rule.tls_sni:
            sni = rule.tls_sni
    t0 = time.monotonic()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(line.host, line.port), timeout)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            ctx.set_alpn_protocols(["http/1.1"])
        except Exception:
            pass
        await asyncio.wait_for(writer.start_tls(ctx, server_hostname=sni, ssl_handshake_timeout=timeout), timeout + 0.5)
        sslobj = writer.get_extra_info("ssl_object")
        der = sslobj.getpeercert(binary_form=True) if sslobj is not None else None
        if not der:
            return False, "TLS 已握手，但拿不到对端证书"
        cert = x509.load_der_x509_certificate(der)
        if not _cert_matches(cert, host):
            try:
                who = cert.subject.rfc4514_string()
            except Exception:
                who = "?"
            return False, f"证书域名不匹配（应匹配 {host}，实际证书：{who[:70]}）"
        req = (
            f"HEAD / HTTP/1.1\r\nHost: {host}\r\nUser-Agent: Orbit-Doctor\r\n"
            "Accept: */*\r\nConnection: close\r\n\r\n"
        )
        writer.write(req.encode("ascii"))
        await asyncio.wait_for(writer.drain(), timeout)
        line_bytes = await asyncio.wait_for(reader.readline(), timeout)
        ms = (time.monotonic() - t0) * 1000.0
        parts = line_bytes.decode("latin-1", "replace").strip().split(" ")
        if len(parts) >= 2 and parts[0].startswith("HTTP/") and parts[1].isdigit():
            code = int(parts[1])
            if code < 500:
                return True, f"HTTP {code} · {ms:.0f} ms"
            return False, f"HTTP {code}（服务端错误）· {ms:.0f} ms"
        return False, f"没有收到有效 HTTP 响应（{line_bytes[:40]!r}）"
    except asyncio.TimeoutError:
        return False, "超时"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"[:120]
    finally:
        try:
            if writer is not None:
                writer.close()
        except Exception:
            pass


async def _probe_many(lines, timeout: float = 5.0, concurrency: int = 8) -> list:
    sem = asyncio.Semaphore(concurrency)

    async def one(ln):
        async with sem:
            t = time.monotonic()
            try:
                ok, detail = await strict_probe(ln, timeout)
            except Exception as exc:
                ok, detail = False, str(exc)
            return ln, ok, detail, (time.monotonic() - t) * 1000.0

    return await asyncio.gather(*[one(ln) for ln in lines])


def _check_lines(rep: Report, engine, limit: int) -> None:
    from .lines import LineStore, line_latency_ms

    try:
        store = engine.lines if engine is not None else LineStore(settings_mod.load())
        lines = store.ranked_lines()
    except Exception as exc:
        rep.add("线路", "线路列表", "warn", f"读取线路失败：{exc}")
        return
    if not lines:
        rep.add("线路", "线路列表", "warn", "当前没有线路（还没测速）", "启动一次加速会自动发现并测速")
        return
    try:
        qualifies = {ln.id for ln in store.qualifying()}
    except Exception:
        qualifies = set()
    limit_ms = store.limit_ms()
    probe_lines = [ln for ln in lines if getattr(ln, "kind", "ip") in ("ip", "domain")][: max(1, int(limit))]
    if probe_lines:
        try:
            results = asyncio.run(_probe_many(probe_lines, timeout=5.0, concurrency=8))
        except Exception as exc:
            results = []
            rep.add("线路", "线路严格探测", "warn", f"探测执行失败：{exc}")
        if results:
            passed = [r for r in results if r[1]]
            failed = [r for r in results if not r[1]]
            failed_q = [r for r in failed if r[0].id in qualifies]
            detail = f"探测 {len(results)} 条：{len(passed)} 条证书 + HTTP 校验通过，{len(failed)} 条失败"
            if failed:
                detail += "；失败：" + "；".join(f"{ln.name}（{d}）" for ln, _ok, d, _ms in failed[:3])
            if failed_q:
                rep.add(
                    "线路",
                    "线路严格探测",
                    "fail",
                    detail,
                    "有达标线路证书 / HTTP 校验不通过（疑似无效线路或证书被劫持），到线路页重新测速或删除该自定义线路",
                )
            elif failed:
                rep.add("线路", "线路严格探测", "warn", detail, "失败的都是未达标线路，不影响自动加速；可到线路页重新测速")
            else:
                rep.add("线路", "线路严格探测", "ok", detail)
    best = store.best()
    if best is not None:
        lat = line_latency_ms(best)
        rep.add(
            "线路",
            "达标线路",
            "ok",
            f"达标 {len(qualifies)} 条（延迟上限 {limit_ms:.0f} ms），当前最优「{best.name}」{best.address()} {lat or 0:.0f} ms",
        )
    else:
        rep.add(
            "线路",
            "达标线路",
            "warn",
            f"没有达标线路（延迟上限 {limit_ms:.0f} ms）—— 访问 GitHub 会回退直连或慢线，可能很慢",
            "到「设置 → 常规 → 线路延迟上限」适当调高，或到线路页重新测速",
        )


# ── 端到端：经本机代理（系统信任库）访问 GitHub ──
def _proxy_head(host: str, path: str = "/", timeout: float = 8.0) -> tuple[bool, str]:
    t0 = time.monotonic()
    s = None
    try:
        s = socket.create_connection(("127.0.0.1", config.PROXY_PORT_BASE), timeout=timeout)
        s.settimeout(timeout)
        s.sendall(f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n".encode("ascii"))
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = s.recv(4096)
            if not chunk:
                return False, "代理关闭了连接"
            resp += chunk
            if len(resp) > 16384:
                break
        first = resp.split(b"\r\n", 1)[0].decode("latin-1", "replace")
        if " 200" not in first:
            return False, f"CONNECT 失败：{first[:60]}"
        ctx = ssl.create_default_context()
        ss = ctx.wrap_socket(s, server_hostname=host)
        s = ss
        ss.settimeout(timeout)
        ss.sendall(
            f"HEAD {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: Orbit-Doctor\r\n"
            "Accept: */*\r\nConnection: close\r\n\r\n".encode("ascii")
        )
        data = b""
        while b"\r\n" not in data:
            chunk = ss.recv(4096)
            if not chunk:
                break
            data += chunk
        ms = (time.monotonic() - t0) * 1000.0
        line = data.split(b"\r\n", 1)[0].decode("latin-1", "replace")
        parts = line.split(" ")
        if len(parts) >= 2 and parts[0].startswith("HTTP/") and parts[1].isdigit() and int(parts[1]) < 500:
            return True, f"HTTP {parts[1]} · {ms:.0f} ms"
        return False, f"{line[:60]} · {ms:.0f} ms"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"[:90]
    finally:
        try:
            if s is not None:
                s.close()
        except Exception:
            pass


def _check_connectivity(rep: Report, engine) -> None:
    running = engine is not None and getattr(engine, "state", "") == "running"
    if not running:
        if not _port_listening(config.PROXY_PORT_BASE):
            rep.add("连通性", "经本机代理访问 GitHub", "skip", "加速未启动，跳过端到端实测（启动加速后再体检可验证真实链路）")
            return
    results: list[tuple[str, bool, str]] = []
    try:
        with ThreadPoolExecutor(max_workers=len(PROBE_HOSTS)) as ex:
            futs = {ex.submit(_proxy_head, host, path, 8.0): host for host, path in PROBE_HOSTS}
            for fut, host in futs.items():
                try:
                    ok, detail = fut.result(timeout=12.0)
                except Exception as exc:
                    ok, detail = False, f"{type(exc).__name__}"
                results.append((host, ok, detail))
    except Exception as exc:
        rep.add("连通性", "经本机代理访问 GitHub", "warn", f"执行失败：{exc}")
        return
    order = {h: i for i, (h, _p) in enumerate(PROBE_HOSTS)}
    results.sort(key=lambda r: order.get(r[0], 99))
    detail = "；".join(f"{h} {'正常' if ok else '失败'}（{d}）" for h, ok, d in results)
    gh_ok = any(h == "github.com" and ok for h, ok, _ in results)
    bad = [h for h, ok, _ in results if not ok]
    if not bad:
        rep.add("连通性", "经本机代理访问 GitHub", "ok", detail)
    elif gh_ok:
        rep.add(
            "连通性",
            "经本机代理访问 GitHub",
            "warn",
            detail,
            f"{'、'.join(bad)} 访问失败，通常是这些域名没有达标线路——可调高线路延迟上限或到线路页重新测速",
        )
    else:
        rep.add(
            "连通性",
            "经本机代理访问 GitHub",
            "fail",
            detail,
            "github.com 经代理也访问不通：请检查线路是否达标、防火墙是否拦截，或重新启动加速",
        )


def _check_log(rep: Report) -> None:
    log = config.LOG_FILE
    if not log.exists():
        rep.add("运行记录", "日志", "skip", "还没有日志文件")
        return
    try:
        data = log.read_bytes()
        if len(data) > 300_000:
            data = data[-300_000:]
        text = data.decode("utf-8", "replace")
    except Exception as exc:
        rep.add("运行记录", "日志", "warn", f"读取日志失败：{exc}")
        return
    lines = text.splitlines()
    errs = [ln for ln in lines if "|Error|" in ln]
    if errs:
        rep.add(
            "运行记录",
            "日志错误",
            "warn",
            f"日志里有 {len(errs)} 条错误（最近：{errs[-1][:120]}）",
            "如果问题反复出现，点「导出诊断包」留档排查",
        )
    else:
        rep.add("运行记录", "日志错误", "ok", "最近日志没有错误记录")
    dur = None
    for ln in reversed(lines):
        m = re.search(r"加速已停止（用时 ([0-9.]+) 秒）", ln)
        if m:
            try:
                dur = float(m.group(1))
            except ValueError:
                dur = None
            break
    if dur is None:
        rep.add("运行记录", "上次停止耗时", "skip", "暂无记录（v0.1.5 起会记录停止用时）")
    elif dur > 3.0:
        rep.add("运行记录", "上次停止耗时", "warn", f"{dur:.2f} 秒（偏慢，正常应小于 1 秒）", "可导出诊断包反馈")
    else:
        rep.add("运行记录", "上次停止耗时", "ok", f"{dur:.2f} 秒")


# ────────────────────────────── 对外入口 ──────────────────────────────
def run_checks(engine=None, online: bool = True, fix: bool = False, line_limit: int = 12) -> Report:
    """运行全部体检项。engine 为 None 时按“独立命令行”模式检查（读盘上的设置/线路/证书）。"""
    rep = Report(version=config.VERSION, created_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    if fix:
        try:
            rep.fixed = fix_residuals(engine=engine)
        except Exception:
            rep.fixed = []
    safe_calls = (
        ("环境", lambda: _check_environment(rep, engine)),
        ("残留状态", lambda: _check_state(rep, engine)),
        ("证书", lambda: _check_cert(rep)),
    )
    for group, fn in safe_calls:
        try:
            fn()
        except Exception as exc:
            rep.add(group, "检查执行异常", "warn", f"{type(exc).__name__}: {exc}")
    if online:
        for group, fn in (
            ("线路", lambda: _check_lines(rep, engine, line_limit)),
            ("连通性", lambda: _check_connectivity(rep, engine)),
        ):
            try:
                fn()
            except Exception as exc:
                rep.add(group, "检查执行异常", "warn", f"{type(exc).__name__}: {exc}")
    else:
        rep.add("线路", "联网探测", "skip", "已跳过（离线模式）")
    try:
        _check_log(rep)
    except Exception as exc:
        rep.add("运行记录", "检查执行异常", "warn", f"{type(exc).__name__}: {exc}")
    return rep


def export_package(report: Report | None = None, engine=None, dest_dir: Path | None = None) -> Path:
    """导出诊断包 zip（报告 + 脱敏设置 + 日志尾部），返回 zip 路径。"""
    if report is None:
        report = run_checks(engine=engine, online=True)
    home = Path(config.HOME_DIR)
    out_dir = Path(dest_dir) if dest_dir else (home / "diagnose")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"Orbit-diagnose-v{config.VERSION}-{stamp}.zip"
    sysinfo = {
        "version": config.VERSION,
        "system": f"{_pyplatform.system()} {_pyplatform.release()} {_pyplatform.version()}",
        "python": _pyplatform.python_version(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "home": str(home),
        "proxy_port": config.PROXY_PORT_BASE,
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.txt", report.text())
        z.writestr(
            "report.json",
            json.dumps({"report": report.to_dict(), "sysinfo": sysinfo}, ensure_ascii=False, indent=2),
        )
        try:
            s = dict(settings_mod.load())
            s["api_token"] = "<已脱敏>"
            z.writestr("settings.sanitized.json", json.dumps(s, ensure_ascii=False, indent=2, default=str))
        except Exception:
            pass
        for name in ("orbit.log", "orbit.log.1"):
            try:
                f = home / name
                if f.exists():
                    z.writestr(name, f.read_bytes()[-400_000:])
            except Exception:
                pass
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="orbit-doctor", description="Orbit 轨道 · 体检与诊断")
    ap.add_argument("--offline", action="store_true", help="跳过联网探测（线路严格探测与端到端访问）")
    ap.add_argument("--fix", action="store_true", help="先自动清理残留（仅在没有 Orbit 运行时生效）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--export", action="store_true", help="同时导出诊断包 zip")
    args = ap.parse_args(argv)
    rep = run_checks(online=not args.offline, fix=args.fix)
    if args.json:
        print(json.dumps(rep.to_dict(), ensure_ascii=False, indent=2))
    else:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        print(rep.text())
    if args.export:
        p = export_package(rep)
        print(f"\n诊断包已导出：{p}")
    return 0 if rep.overall() != "fail" else 1


if __name__ == "__main__":
    sys.exit(main())