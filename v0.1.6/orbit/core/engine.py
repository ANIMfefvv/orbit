"""引擎：后台线程跑 asyncio 事件循环，管理加速生命周期（模式、监听端口、系统集成、线路刷新、用量统计）。"""
from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path

from . import certs as certs_mod
from . import config, dnsclient, logfile, projects, store, syscfg
from .certs import CertService
from .dnsserver import DnsServer
from .lines import LineStore, deep_scan, line_latency_ms, line_too_slow, line_usable, measure_line
from .platform import get_platform
from .resolver import Resolver
from .server import Server
from .settings import Settings, load as load_settings

MODE_LABELS = {
    "auto": "自动",
    "hosts": "hosts 模式",
    "dns": "DNS 模式",
    "pac": "PAC 模式",
    "system": "系统代理模式",
    "proxy": "本机正向代理模式",
}


class Engine:
    def __init__(self, settings: Settings | None = None):
        self.settings: Settings = settings if settings is not None else load_settings()
        self.projects = projects.Projects.load()
        self.domain_set = self.projects.domain_set()
        self.usage = store.Usage()
        self.endpoints = store.Endpoints()
        self.certs = CertService(self.domain_set.hosts(), self.domain_set.patterns())
        self.lines = LineStore(self.settings)
        self.resolver = Resolver(self._servers_now, on_change=self._on_resolve_change)
        self._client_ctx = certs_mod.client_context()
        self.server = Server(self)
        self.dns = DnsServer(self._dns_match, lambda: list(config.PLAIN_DNS_SERVERS))
        self.api = None  # 由 apiserver 挂载：api.start(engine) 后这里保存服务对象
        self.platform = get_platform()

        self._loop = asyncio.new_event_loop()
        self._thread: threading.Thread | None = None
        self._state_lock = threading.RLock()
        self.state = "stopped"  # stopped | starting | running | stopping | error
        self.active_mode = ""
        self.started_at = 0.0
        self.last_stop_s = 0.0
        self.last_error = ""
        self._startup_actions: list[str] = []
        self._ca_trusted = False
        self._servers: list[tuple[int, asyncio.AbstractServer]] = []
        self._tasks: list[asyncio.Task] = []
        self._listeners: list = []
        self._log_listener = None
        self._deep_task: asyncio.Task | None = None
        self._last_deep_at: float = 0.0
        self._client_tasks: set = set()  # 当前还活着的客户端连接处理器（停止时强制断开，不让 wait_closed 干等）

    # ══════════════ hub 接口（给 Server 用） ══════════════
    def _servers_now(self) -> list[str]:
        s = self.settings.get("dns_servers") or []
        return list(s) if s else list(config.DEFAULT_DNS_SERVERS)

    def client_ctx(self):
        return self._client_ctx

    def pac_script(self) -> str:
        ds = self.domain_set
        exact = ds.hosts()
        pats = ds.patterns()
        conds = [f'host == "{h}"' for h in exact] + [f'shExpMatch(host, "{p}")' for p in pats]
        out = ["function FindProxyForURL(url, host) {", "  host = host.toLowerCase();"]
        if conds:
            out.append("  if (" + " || ".join(conds) + ") {")
            out.append(f'    return "PROXY 127.0.0.1:{config.PROXY_PORT_BASE}; DIRECT";')
            out.append("  }")
        out.append('  return "DIRECT";')
        out.append("}")
        return "\n".join(out)

    def _dns_match(self, host: str) -> bool:
        return self.domain_set.match(host) is not None

    def note_result(self, line_id: str, ok: bool, ms: float | None) -> None:
        if not line_id:
            return
        ln = self.lines.get(line_id)
        if ln is None:
            return
        before = ln.cooldown_until
        ln.record(ok, ms, cooldown=float(self.settings.get("failure_cooldown", 30.0)))
        if ln.cooldown_until > before and ln.cooldown_until > time.time():
            left = int(max(0, ln.cooldown_until - time.time()))
            logfile.info(f"线路「{ln.name}」连续失败 {ln.consec_fail} 次，冷却 {left}s", "Engine")
            self._emit({"type": "lines"})
        elif ok and before > 0:
            self._emit({"type": "lines"})

    def _on_resolve_change(self, host: str, old: str, new: str) -> None:
        logfile.info(f"{host} 的解析 IP 变化：{old} → {new}，清空连接池", "Engine")
        try:
            self.server.pool.clear()
        except Exception:
            pass

    # ══════════════ 线程与事件循环 ══════════════
    def ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._loop = asyncio.new_event_loop()

        def runner():
            asyncio.set_event_loop(self._loop)
            self._loop.run_forever()

        self._thread = threading.Thread(target=runner, name="orbit-engine", daemon=True)
        self._thread.start()

    def _submit(self, coro, timeout: float | None = None):
        self.ensure_thread()
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout) if timeout is not None else fut

    # ══════════════ 监听 ══════════════
    def _emit(self, event: dict) -> None:
        for cb in list(self._listeners):
            try:
                cb(event)
            except Exception:
                pass

    def add_listener(self, cb) -> None:
        if cb not in self._listeners:
            self._listeners.append(cb)

    def remove_listener(self, cb) -> None:
        try:
            self._listeners.remove(cb)
        except ValueError:
            pass

    def _set_state(self, state: str) -> None:
        self.state = state
        self._emit({"type": "state", "state": state, "mode": self.active_mode, "error": self.last_error})

    def _log(self, msg: str, level: str = "Info") -> None:
        logfile.write(msg, level, "Engine")

    # ══════════════ 启动 ══════════════
    def start(self, timeout: float = 45.0) -> bool:
        """阻塞直到启动完成（成功 True）。可在任意线程调用。"""
        try:
            return bool(self._submit(self._start(), timeout))
        except Exception as exc:
            self.state = "error"
            self.last_error = str(exc)
            return False

    def stop(self, timeout: float = 30.0) -> bool:
        try:
            return bool(self._submit(self._stop(), timeout))
        except Exception as exc:
            logfile.error(f"停止失败：{type(exc).__name__} {exc}".rstrip(), "Engine")
            return False

    def shutdown(self) -> None:
        """应用退出时调用：停止加速 + 关闭事件循环线程。"""
        try:
            self.stop(timeout=8.0)
        except Exception:
            pass
        try:
            if self._loop.is_running():
                self._loop.call_soon_threadsafe(self._loop.stop)
            if self._thread is not None:
                self._thread.join(timeout=3.0)
        except Exception:
            pass
        try:
            self.certs.close_runtime()
        except Exception:
            pass

    def resolve_actual_mode(self, mode: str, trusted: bool | None = None) -> str:
        if mode != "auto":
            return mode
        p = self.platform
        try:
            if p.can_write_hosts() and p.is_admin():
                if trusted is None:
                    trusted = self.certs.is_trusted()
                if trusted:
                    return "hosts"
        except Exception:
            pass
        return "pac"

    def mitm_ready(self) -> bool:
        """根证书已被系统信任时才做本地 TLS 终止（MITM）；否则走纯隧道透传。"""
        return bool(self._ca_trusted)

    async def _start(self) -> bool:
        with self._state_lock:
            if self.state == "running":
                return True
            self.state = "starting"
            self.last_error = ""
        self._emit({"type": "state", "state": "starting"})
        try:
            ok = await self._do_start()
        except Exception as exc:
            self.last_error = str(exc)
            logfile.exception(f"启动失败：{exc}", "Engine")
            ok = False
        if not ok:
            await self._teardown(rollback=True)
            with self._state_lock:
                self.state = "error"
            self._emit({"type": "state", "state": "error", "error": self.last_error})
            return False
        self.started_at = time.time()
        with self._state_lock:
            self.state = "running"
        self._set_state("running")
        self._log(f"加速已启动（{MODE_LABELS.get(self.active_mode, self.active_mode)}）")
        return True

    async def _do_start(self) -> bool:
        self.domain_set = self.projects.domain_set()
        self.certs.hosts = sorted({h for h in self.domain_set.hosts()})
        self.certs.patterns = sorted({p for p in self.domain_set.patterns()})
        self.resolver.set_servers(self._servers_now())

        # 1) 上次异常残留对账
        actions = await asyncio.to_thread(syscfg.recover_from_state)
        if actions:
            self._startup_actions = actions
            self._log("检测到上次异常退出，已自动恢复：" + "、".join(actions), "Warn")

        # 2) 证书：已信任则直接可用。
        # 不再在后台自动调 certutil 安装——那会在启动加速时弹出 Windows 安全确认框与黑框，
        # 对只想安静用 PAC / 系统代理的人来说很打扰。管理员可直写注册表（无弹窗），
        # 普通用户留给「设置 → 证书与安全」里的按钮显式触发。
        self.certs.ensure_ca()
        trusted = await asyncio.to_thread(self.certs.is_trusted)
        if not trusted and await asyncio.to_thread(self.platform.is_admin):
            trusted = await asyncio.to_thread(self.certs.install_trust)
        self._ca_trusted = bool(trusted)

        mode = self.resolve_actual_mode(str(self.settings.get("mode") or "auto"), trusted)
        self.active_mode = mode
        self._log(f"准备启动：设置模式 {self.settings.get('mode')} → 实际使用 {MODE_LABELS.get(mode, mode)}")
        if not trusted:
            if mode in ("hosts", "dns"):
                raise RuntimeError(
                    "hosts / DNS 模式需要系统信任 Orbit 根证书。请先到「设置 → 证书与安全」安装证书（会弹出一次 Windows 确认框），或把模式改为 PAC / 系统代理"
                )
            self._log("Orbit 根证书尚未被系统信任：本次以隧道透传方式加速（不解密 HTTPS），可在「设置 → 证书与安全」安装证书启用完整加速", "Warn")

        # 3) 监听端口
        await self._bind_servers(mode)

        # 4) DNS 模式需要本地 53
        if mode == "dns":
            try:
                await self.dns.start("127.0.0.1", 53, ipv6=str(self.settings.get("ipv6", "auto")) != "off")
            except Exception as exc:
                raise RuntimeError(f"本地 DNS（127.0.0.1:53）启动失败：{exc}") from exc

        # 5) 系统集成
        state: dict = {"mode": mode, "pid": None}
        p = self.platform
        if mode == "hosts":
            if not await asyncio.to_thread(syscfg.apply_hosts, self.domain_set.hosts()):
                raise RuntimeError("写入 hosts 失败（需要管理员权限）")
            state["hosts"] = True
            snap = await asyncio.to_thread(syscfg.override_add, list(self.domain_set.hosts()) + list(self.domain_set.patterns()))
            if snap:
                state["override"] = snap
        elif mode == "dns":
            snap = await asyncio.to_thread(p.dns_snapshot)
            if not snap:
                raise RuntimeError("读取网卡 DNS 设置失败")
            ok = await asyncio.to_thread(p.dns_apply, snap, "127.0.0.1", "223.5.5.5")
            if not ok:
                raise RuntimeError("修改网卡 DNS 失败（需要管理员权限）")
            state["dns"] = snap
        elif mode == "pac":
            snap = await asyncio.to_thread(p.proxy_snapshot)
            ok = await asyncio.to_thread(p.proxy_set_pac, f"http://127.0.0.1:{config.PROXY_PORT_BASE}{config.PAC_PATH}")
            if not ok:
                raise RuntimeError("设置系统 PAC 代理失败")
            state["pac"] = snap
        elif mode == "system":
            snap = await asyncio.to_thread(p.proxy_snapshot)
            ok = await asyncio.to_thread(p.proxy_set_system, "127.0.0.1", config.PROXY_PORT_BASE, "<local>")
            if not ok:
                raise RuntimeError("设置系统代理失败")
            state["pac"] = snap

        # 6) git 配置
        prev_ssl = await asyncio.to_thread(syscfg.git_sslverify_apply)
        if prev_ssl is None or str(prev_ssl).lower() != "false":
            state["sslverify_changed"] = True
            state["sslverify"] = prev_ssl
        if mode in ("pac", "system"):
            gp = await asyncio.to_thread(syscfg.git_proxy_apply, f"http://127.0.0.1:{config.PROXY_PORT_BASE}")
            if gp:
                state["git_proxy"] = gp

        # 7) 记录状态（崩溃恢复用）
        await asyncio.to_thread(syscfg.save_state, state)

        # 8) 预热：首次解析 + 线路测速
        try:
            await asyncio.wait_for(self._refresh_lines_async(discover=True), 25.0)
        except Exception as exc:
            logfile.warn(f"首次线路刷新超时或失败：{exc}", "Engine")
        asyncio.ensure_future(self._prewarm())

        # 9) 后台循环
        self._tasks = [
            asyncio.create_task(self._refresh_loop()),
            asyncio.create_task(self._usage_loop()),
        ]
        # 10) 后台深度搜索：首次预热完成后，再去 GitHub 官方入口池里找更快的节点（不阻塞启动）
        self._start_deep_scan(delay=1.5)
        return True

    # ── 深度搜索调度 ──
    def _start_deep_scan(self, delay: float = 0.5, min_interval: float = 0.0) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            try:
                loop = self._loop
            except Exception:
                return
        try:
            now = time.time()
            if min_interval and now - self._last_deep_at < min_interval:
                return
            if self._deep_task is not None and not self._deep_task.done():
                return
            self._last_deep_at = now
            self._deep_task = loop.create_task(self._deep_scan_async(delay))
        except Exception as exc:
            logfile.debug(f"调度深度搜索失败：{exc}", "Engine")

    async def _deep_scan_async(self, delay: float) -> None:
        try:
            if delay > 0:
                await asyncio.sleep(delay)
            found = await deep_scan()
            if not found:
                return
            added = self.lines.merge_deep(found)
            if added:
                logfile.info(
                    f"深度搜索更新 {added} 条官方入口线路（当前自动线路 {len(self.lines.auto)} 条）",
                    "Engine",
                )
                self._after_lines_changed()
                self._emit({"type": "lines"})
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logfile.debug(f"深度搜索失败：{exc}", "Engine")
        finally:
            self._deep_task = None

    async def _track_client(self, handler, reader, writer) -> None:
        """包一层客户端处理器：登记存活任务，结束时兜底关闭连接。"""
        task = asyncio.current_task()
        if task is not None:
            self._client_tasks.add(task)
        try:
            await handler(reader, writer)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        finally:
            if task is not None:
                self._client_tasks.discard(task)
            try:
                writer.close()
            except Exception:
                pass

    async def _bind_servers(self, mode: str) -> None:
        ports: list[tuple[int, object, str]] = [(config.PROXY_PORT_BASE, self.server.handle_proxy, "HTTP 代理/PAC")]
        if mode in ("hosts", "dns"):
            ports += [
                (config.HTTPS_PORT_BASE, self.server.handle_443, "HTTPS"),
                (config.HTTP_PORT_BASE, self.server.handle_80, "HTTP"),
                (config.GIT_PORT_BASE, self.server.handle_git, "Git"),
            ]
        for port, handler, label in ports:
            async def _serve(reader, writer, _handler=handler):
                await self._track_client(_handler, reader, writer)

            try:
                srv = await asyncio.start_server(_serve, config.BIND_HOST, port, backlog=256, limit=65536)
                self._servers.append((port, srv))
            except OSError as exc:
                critical = port == config.PROXY_PORT_BASE or (mode in ("hosts", "dns") and port == config.HTTPS_PORT_BASE)
                if critical:
                    raise RuntimeError(
                        f"无法监听 {config.BIND_HOST}:{port}（{label}）：端口可能被其它程序占用（例如仍在运行的旧版 GHX），请关闭后重试。〔{exc}〕"
                    ) from exc
                logfile.warn(f"端口 {port}（{label}）不可用，已跳过：{exc}", "Engine")
        self.server.pool.bind()
        self._log("监听端口：" + "、".join(str(p) for p, _ in self._servers))

    async def _prewarm(self) -> None:
        try:
            hosts = list(config.CORE_DOMAINS)
            await asyncio.gather(*[self.resolver.resolve(h) for h in hosts], return_exceptions=True)
        except Exception:
            pass

    # ══════════════ 停止 ══════════════
    async def _stop(self) -> bool:
        with self._state_lock:
            if self.state == "stopped":
                return True
            self.state = "stopping"
        self._emit({"type": "state", "state": "stopping"})
        t_stop = time.monotonic()
        try:
            await self._teardown(rollback=False)
        except Exception as exc:
            logfile.error(f"停止清理出错：{type(exc).__name__} {exc}".rstrip(), "Engine")
        finally:
            with self._state_lock:
                self.state = "stopped"
            self.active_mode = ""
            self.started_at = 0.0
            self.last_stop_s = time.monotonic() - t_stop
            self._emit({"type": "state", "state": "stopped"})
            self._log(f"加速已停止（用时 {self.last_stop_s:.2f} 秒），系统设置已恢复")
        return True

    async def _teardown(self, rollback: bool = False) -> None:
        # 1) 先还原系统设置（系统代理 / PAC / hosts / DNS / git）：让浏览器和 git 立刻恢复正常，
        #    不依赖后面清理连接的速度。
        try:
            actions = await asyncio.wait_for(asyncio.to_thread(syscfg.recover_from_state), 10.0)
            if actions:
                self._log("已恢复系统设置：" + "、".join(actions))
        except asyncio.TimeoutError:
            logfile.warn("恢复系统设置超时，稍后启动时会再次自动还原", "Engine")
        except Exception as exc:
            logfile.error(f"恢复系统设置出错：{exc}", "Engine")
        # 2) 停掉后台循环与深度搜索任务
        for t in self._tasks:
            t.cancel()
        if self._tasks:
            try:
                await asyncio.wait_for(asyncio.gather(*self._tasks, return_exceptions=True), 2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        self._tasks = []
        deep = self._deep_task
        self._deep_task = None
        if deep is not None and not deep.done():
            deep.cancel()
            try:
                await asyncio.wait_for(asyncio.gather(deep, return_exceptions=True), 1.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        # 3) 关闭监听端口，并强制断开所有还挂着的客户端连接
        #    （Python 3.12+ 的 Server.wait_closed 会一直等到所有连接结束，浏览器空闲长连接会让停止卡住 30 秒以上）
        servers = list(self._servers)
        self._servers = []
        for _port, srv in servers:
            try:
                srv.close()
            except Exception:
                pass
        clients = [t for t in list(self._client_tasks) if not t.done()]
        for t in clients:
            t.cancel()
        for _port, srv in servers:
            for name in ("abort_clients", "close_clients"):  # Python 3.13+：直接断开底层传输
                fn = getattr(srv, name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
                    break
        if clients:
            try:
                await asyncio.wait_for(asyncio.gather(*clients, return_exceptions=True), 2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        for _port, srv in servers:
            try:
                await asyncio.wait_for(srv.wait_closed(), 1.5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            except Exception:
                pass
        self._client_tasks.clear()
        try:
            self.server.close_all()
        except Exception:
            pass
        try:
            await asyncio.wait_for(self.dns.stop(), 2.0)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            pass
        except Exception:
            pass
        try:
            await asyncio.to_thread(self.usage.save, True)
            await asyncio.to_thread(self.endpoints.save, True)
        except Exception:
            pass

    # ══════════════ 后台循环 ══════════════
    async def _usage_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(1.0)
                try:
                    self.usage.add(0, 0, 0, 1.0)
                    self.usage.save()
                    self.endpoints.save()
                except Exception:
                    pass
        except asyncio.CancelledError:
            return

    async def _refresh_loop(self) -> None:
        try:
            next_wait = float(self.settings.get("refresh_interval", 30.0) or 30.0)
            while True:
                await asyncio.sleep(max(6.0, next_wait))
                interval = float(self.settings.get("refresh_interval", 30.0) or 30.0)
                next_wait = max(10.0, interval)
                if self.state != "running":
                    continue
                try:
                    await self._refresh_lines_async(discover=True)
                except Exception as exc:
                    logfile.warn(f"定时刷新线路失败：{exc}", "Engine")
                # 没有任何 ≤ 上限的达标线路时缩短重测间隔，尽快找到可用线路
                if not self.lines.qualifying():
                    next_wait = min(next_wait, 8.0)
                # 每 5 分钟在后台再搜一轮 GitHub 官方入口池，持续发现更快的节点
                if time.time() - self._last_deep_at > 300.0:
                    self._start_deep_scan(delay=0.0)
        except asyncio.CancelledError:
            return

    async def _refresh_lines_async(self, discover: bool = True) -> None:
        await self.lines.refresh(
            self._servers_now(),
            int(self.settings.get("measure_concurrency", config.MEASURE_CONCURRENCY) or config.MEASURE_CONCURRENCY),
            float(self.settings.get("speed_timeout", config.SPEED_CONNECT_TIMEOUT) or config.SPEED_CONNECT_TIMEOUT),
            discover=discover,
        )
        self._after_lines_changed()

    def _after_lines_changed(self) -> None:
        """达标线路（best）变化后清空连接池并重新建连，实现「变慢/失效自动切换」。

        v0.1.6：没有达标线路时改用「备选线路」（仍存活但超过延迟上限的最优一条），日志与界面都会标出来。
        """
        best = self.lines.best()
        fb = self.lines.fallback_best() if best is None else None
        new_id = best.id if best else (f"fb:{fb.id}" if fb is not None else "")
        old_id = getattr(self, "_best_line_id", "")
        self._best_line_id = new_id
        if new_id != old_id:
            if old_id or new_id:
                if best is not None:
                    new_label = best.id
                elif fb is not None:
                    ms = line_latency_ms(fb)
                    new_label = f"备选「{fb.name}」{ms:.0f} ms（暂无达标线路，仍可用）" if ms is not None else f"备选「{fb.name}」"
                else:
                    new_label = "无（暂无可用线路）"
                logfile.info(f"当前自动线路切换：{old_id or '无'} → {new_label}", "Engine")
            try:
                self.server.pool.clear()
            except Exception:
                pass
        self._emit({"type": "lines"})

    # ══════════════ 对外：线路管理（供 UI 调用） ══════════════
    def refresh_lines_now(self) -> None:
        self._submit(self._refresh_lines_async(discover=True))
        # 手动刷新时顺带做一轮深度搜索（60 秒节流），无需等待
        self._submit(self._schedule_deep_from_thread())

    async def _schedule_deep_from_thread(self) -> None:
        self._start_deep_scan(delay=0.3, min_interval=60.0)

    def add_line(self, name: str, kind: str, host: str, port: int = 443, note: str = "") -> dict | None:
        try:
            return self._submit(self._add_line_async(name, kind, host, port, note), 15.0)
        except Exception as exc:
            logfile.error(f"新增线路失败：{exc}", "Engine")
            return None

    async def _add_line_async(self, name: str, kind: str, host: str, port: int, note: str) -> dict:
        ln = self.lines.add_custom(name, kind, host, port, note)
        # 立即测速
        try:
            if ln.kind == "domain":
                ip, _ttl, _ms = await dnsclient.resolve_a(ln.host, self._servers_now())
                if ip:
                    ln.last_ip = ip
        except Exception:
            pass
        asyncio.ensure_future(self._measure_custom(ln))
        self._emit({"type": "lines"})
        return ln.to_dict()

    async def _measure_custom(self, ln) -> None:
        try:
            await measure_line(ln, timeout=float(self.settings.get("speed_timeout", config.SPEED_CONNECT_TIMEOUT) or 5.0))
        except Exception:
            pass
        self._emit({"type": "lines"})

    def remove_line(self, line_id: str) -> bool:
        ok = self.lines.remove_custom(line_id)
        if ok:
            self._emit({"type": "lines"})
        return ok

    def set_line_enabled(self, line_id: str, enabled: bool) -> bool:
        ok = self.lines.set_enabled(line_id, enabled)
        if ok:
            self._emit({"type": "lines"})
        return ok

    def update_line(self, line_id: str, name: str | None = None, note: str | None = None) -> bool:
        ok = self.lines.update_custom(line_id, name, note)
        if ok:
            self._emit({"type": "lines"})
        return ok

    # ══════════════ 对外：设置与证书 ══════════════
    def reload_domains(self) -> None:
        self.projects = projects.Projects.load()
        self.domain_set = self.projects.domain_set()
        self.certs.hosts = sorted({h for h in self.domain_set.hosts()})
        self.certs.patterns = sorted({p for p in self.domain_set.patterns()})
        self._emit({"type": "lines"})

    def cert_status(self) -> dict:
        """（阻塞，可放线程里调）返回证书与信任状态。"""
        try:
            self.certs.ensure_ca()
            trusted = self.certs.is_trusted()
            self._ca_trusted = trusted
            return {
                "installed": trusted,
                "subject": config.CA_SUBJECT,
                "sha1": self.certs.thumbprint(),
                "sha256": self.certs.sha256_fingerprint(),
                "path": str(config.CA_CERT_FILE),
                "admin": self.platform.is_admin(),
            }
        except Exception as exc:
            return {"installed": False, "subject": config.CA_SUBJECT, "sha1": "", "sha256": "", "path": str(config.CA_CERT_FILE), "admin": False, "error": str(exc)}

    def install_cert(self) -> bool:
        ok = self.certs.install_trust()
        self._ca_trusted = bool(ok)
        return ok

    def uninstall_cert(self) -> bool:
        ok = self.certs.uninstall_trust()
        self._ca_trusted = False
        return ok

    def open_cert_folder(self) -> None:
        """在文件管理器里打开证书目录。"""
        try:
            config.CA_DIR.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        try:
            import os
            import subprocess
            import sys

            path = str(config.CA_DIR)
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as exc:
            logfile.warn(f"打开证书目录失败：{exc}", "Engine")

    # ══════════════ 快照 ══════════════
    def snapshot(self) -> dict:
        now = time.time()
        limit = self.lines.limit_ms()
        usable_count = 0
        slow_count = 0
        lines = []
        for ln in self.lines.all_lines():
            ms = line_latency_ms(ln)
            usable = line_usable(ln, limit)
            slow = line_too_slow(ln, limit)
            if usable:
                usable_count += 1
            elif slow:
                slow_count += 1
            status = ln.status_text()
            if slow:
                status = f"{ms:.0f} ms · 过慢"
            lines.append(
                {
                    "id": ln.id,
                    "name": ln.name,
                    "kind": ln.kind,
                    "host": ln.host,
                    "port": ln.port,
                    "address": ln.address(),
                    "note": ln.note,
                    "enabled": ln.enabled,
                    "auto": ln.auto,
                    "status": status,
                    "tls_ok": ln.tls_ok,
                    "score": round(ln.score, 2),
                    "ms": round(ms, 1) if ms is not None else None,
                    "ok": ln.ok_count,
                    "fail": ln.fail_count,
                    "cooldown": round(max(0.0, ln.cooldown_until - now), 1),
                    "last_tested": ln.last_tested,
                    "usable": usable,
                    "slow": slow,
                }
            )
        best = self.lines.best()
        fb = self.lines.fallback_best() if best is None else None
        running = self.state == "running"
        try:
            is_admin = self.platform.is_admin()
        except Exception:
            is_admin = False
        api_info = {}
        if self.api is not None:
            try:
                api_info = self.api.info()
            except Exception:
                api_info = {}
        return {
            "state": self.state,
            "mode_setting": self.settings.get("mode"),
            "mode": self.active_mode,
            "mode_label": MODE_LABELS.get(self.active_mode, self.active_mode),
            "started_at": self.started_at,
            "uptime": (now - self.started_at) if (running and self.started_at) else 0.0,
            "error": self.last_error,
            "active_line": best.name if best else "",
            "active_line_id": best.id if best else "",
            "active_ms": (round(line_latency_ms(best), 0) if best and line_latency_ms(best) is not None else None),
            "fallback_line": fb.name if fb is not None else "",
            "fallback_line_id": fb.id if fb is not None else "",
            "fallback_ms": (round(line_latency_ms(fb), 0) if fb is not None and line_latency_ms(fb) is not None else None),
            "using_fallback": bool(best is None and fb is not None),
            "max_latency_ms": limit,
            "lines_usable": usable_count,
            "lines_slow": slow_count,
            "lines": lines,
            "lines_last_refresh": self.lines.last_refresh,
            "usage": self.usage.snapshot(),
            "dns": dict(self.dns.stats),
            "server": dict(self.server.stats),
            "ca_trusted": self._ca_trusted,
            "is_admin": is_admin,
            "startup_actions": list(self._startup_actions),
            "api": api_info,
            "cert_path": str(config.CA_CERT_FILE),
        }


def _touch(path: Path) -> None:  # pragma: no cover - 保留给调试
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)