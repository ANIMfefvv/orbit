"""macOS 平台实现：hosts、networksetup 代理/DNS、LaunchAgents 自启、security 证书。

说明：本模块按 macOS 自带命令规范实现，但开发机为 Windows，尚未在真机验证。
"""
from __future__ import annotations

import os
import plistlib
import shlex
import subprocess
import tempfile
from pathlib import Path

from .base import Platform, run_cmd

LAUNCH_AGENT = Path.home() / "Library" / "LaunchAgents" / "com.orbit.app.plist"
PROXY_SERVICES_CACHE: list[str] | None = None


class MacPlatform(Platform):
    name = "macos"

    def __init__(self):
        self._services: list[str] = []
        try:
            rc, out, _ = run_cmd(["networksetup", "-listallnetworkservices"], timeout=15)
            if rc == 0:
                # 第一行是说明文字，以 * 开头的服务被禁用
                self._services = [s.strip() for s in out.splitlines()[1:] if s.strip() and not s.strip().startswith("*")]
        except Exception:
            self._services = []

    def is_admin(self) -> bool:
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False

    def _sudo(self, shell_cmd: str) -> bool:
        """用 osascript 向用户请求管理员授权执行一条 shell 命令。"""
        script = f'do shell script {self._osa_quote(shell_cmd)} with administrator privileges'
        rc, _, _ = run_cmd(["osascript", "-e", script], timeout=60)
        return rc == 0

    @staticmethod
    def _osa_quote(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    # ───────── hosts ─────────
    def hosts_path(self) -> Path:
        return Path("/etc/hosts")

    def can_write_hosts(self) -> bool:
        try:
            with open(self.hosts_path(), "r+b"):
                return True
        except OSError:
            return self.is_admin()

    def write_hosts(self, text: str) -> bool:
        try:
            with open(self.hosts_path(), "w", encoding="utf-8") as fh:
                fh.write(text)
            return True
        except OSError:
            tmp = Path(tempfile.mkstemp(prefix="orbit-hosts-", suffix=".txt")[1])
            try:
                tmp.write_text(text, encoding="utf-8")
                return self._sudo(f"/bin/cp {shlex.quote(str(tmp))} /etc/hosts")
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    # ───────── 系统代理（networksetup） ─────────
    def _proxy_snap_for(self, svc: str) -> dict:
        snap = {}
        rc, out, _ = run_cmd(["networksetup", "-getwebproxy", svc], timeout=10)
        if rc == 0:
            snap["web"] = out
        rc, out, _ = run_cmd(["networksetup", "-getsecurewebproxy", svc], timeout=10)
        if rc == 0:
            snap["secure"] = out
        rc, out, _ = run_cmd(["networksetup", "-getautoproxyurl", svc], timeout=10)
        if rc == 0:
            snap["auto"] = out
        return snap

    def proxy_snapshot(self) -> dict | None:
        if not self._services:
            return None
        return {svc: self._proxy_snap_for(svc) for svc in self._services}

    def _set_pac(self, svc: str, url: str) -> None:
        run_cmd(["networksetup", "-setautoproxyurl", svc, url], timeout=10)
        run_cmd(["networksetup", "-setautoproxystate", svc, "on"], timeout=10)
        run_cmd(["networksetup", "-setwebproxystate", svc, "off"], timeout=10)
        run_cmd(["networksetup", "-setsecurewebproxystate", svc, "off"], timeout=10)

    def proxy_set_pac(self, pac_url: str) -> bool:
        if not self._services:
            return False
        for svc in self._services:
            self._set_pac(svc, pac_url)
        return True

    def proxy_set_system(self, host: str, port: int, override: str | None = None) -> bool:
        if not self._services:
            return False
        for svc in self._services:
            run_cmd(["networksetup", "-setautoproxystate", svc, "off"], timeout=10)
            run_cmd(["networksetup", "-setwebproxy", svc, host, str(port)], timeout=10)
            run_cmd(["networksetup", "-setsecurewebproxy", svc, host, str(port)], timeout=10)
        return True

    def _restore_snap_for(self, svc: str, snap: dict) -> None:
        # 解析形如 "Enabled: 1\nServer: 127.0.0.1\nPort: 38457\nAuthenticated Proxy Enabled: 0" 的文本
        def parse(text: str) -> dict:
            out = {}
            for line in (text or "").splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    out[k.strip().lower()] = v.strip()
            return out

        web = parse(snap.get("web", ""))
        if web.get("enabled") == "1":
            run_cmd(["networksetup", "-setwebproxy", svc, web.get("server", ""), str(web.get("port", "0"))], timeout=10)
            run_cmd(["networksetup", "-setwebproxystate", svc, "on"], timeout=10)
        else:
            run_cmd(["networksetup", "-setwebproxystate", svc, "off"], timeout=10)
        sec = parse(snap.get("secure", ""))
        if sec.get("enabled") == "1":
            run_cmd(["networksetup", "-setsecurewebproxy", svc, sec.get("server", ""), str(sec.get("port", "0"))], timeout=10)
            run_cmd(["networksetup", "-setsecurewebproxystate", svc, "on"], timeout=10)
        else:
            run_cmd(["networksetup", "-setsecurewebproxystate", svc, "off"], timeout=10)
        auto = parse(snap.get("auto", ""))
        if auto.get("enabled") == "1" and auto.get("url"):
            run_cmd(["networksetup", "-setautoproxyurl", svc, auto.get("url", "")], timeout=10)
            run_cmd(["networksetup", "-setautoproxystate", svc, "on"], timeout=10)
        else:
            run_cmd(["networksetup", "-setautoproxystate", svc, "off"], timeout=10)

    def proxy_restore(self, snap: dict | None) -> bool:
        if not snap:
            return True
        for svc, s in snap.items():
            try:
                self._restore_snap_for(svc, s)
            except Exception:
                pass
        return True

    # ───────── 网卡 DNS（networksetup） ─────────
    @staticmethod
    def _get_dns(svc: str) -> list[str]:
        rc, out, _ = run_cmd(["networksetup", "-getdnsservers", svc], timeout=10)
        if rc != 0 or "aren't any" in out.lower() or "没有" in out:
            return []
        return [s.strip() for s in out.splitlines() if s.strip()]

    def dns_snapshot(self) -> list | None:
        if not self._services:
            return None
        return [{"service": svc, "servers": self._get_dns(svc)} for svc in self._services]

    def dns_apply(self, snap: list, server: str = "127.0.0.1", backup: str = "223.5.5.5") -> bool:
        if not snap:
            return False
        ok = True
        for row in snap:
            rc, _, _ = run_cmd(["networksetup", "-setdnsservers", row["service"], server, backup], timeout=15)
            ok = ok and rc == 0
        return ok

    def dns_restore(self, snap: list) -> bool:
        if not snap:
            return True
        ok = True
        for row in snap:
            servers = row.get("servers") or []
            cmd = ["networksetup", "-setdnsservers", row["service"]] + (servers if servers else ["Empty"])
            rc, _, _ = run_cmd(cmd, timeout=15)
            ok = ok and rc == 0
        return ok

    # ───────── 私钥保护（本机文件权限 600；macOS 上不加 Keychain 复杂逻辑） ─────────
    def protect_secret(self, data: bytes) -> bytes:
        return b"PLAIN1:" + data

    # ───────── 开机自启（LaunchAgents） ─────────
    def set_autostart(self, enabled: bool, cmd: str) -> bool:
        try:
            if enabled:
                LAUNCH_AGENT.parent.mkdir(parents=True, exist_ok=True)
                argv = shlex.split(cmd)
                plist = {
                    "Label": "com.orbit.app",
                    "ProgramArguments": argv,
                    "RunAtLoad": True,
                    "KeepAlive": False,
                }
                with open(LAUNCH_AGENT, "wb") as fh:
                    plistlib.dump(plist, fh)
            elif LAUNCH_AGENT.exists():
                LAUNCH_AGENT.unlink()
            return True
        except OSError:
            return False

    def autostart_enabled(self) -> bool:
        return LAUNCH_AGENT.exists()

    # ───────── 证书信任（security） ─────────
    def install_cert(self, cert_path: Path, cn: str) -> bool:
        ok = self._sudo(
            f"/usr/bin/security add-trusted-cert -d -r trustRoot "
            f"-k /Library/Keychains/System.keychain {shlex.quote(str(cert_path))}"
        )
        if not ok:
            # 退回到用户登录钥匙串
            rc, _, _ = run_cmd(["security", "add-trusted-cert", "-r", "trustRoot", "-k", str(Path.home() / "Library/Keychains/login.keychain-db"), str(cert_path)], timeout=30)
            return rc == 0
        return True

    def uninstall_cert(self, cn: str, thumbprint: str | None = None) -> bool:
        # 删除系统钥匙串里的证书
        ok = self._sudo(f"/usr/bin/security delete-certificate -c {shlex.quote(cn)} /Library/Keychains/System.keychain")
        rc, _, _ = run_cmd(["security", "delete-certificate", "-c", cn, str(Path.home() / "Library/Keychains/login.keychain-db")], timeout=30)
        return ok or rc == 0

    def cert_installed(self, cn: str, thumbprint: str | None = None) -> bool:
        rc, out, _ = run_cmd(["security", "find-certificate", "-c", cn, "-a", "/Library/Keychains/System.keychain"], timeout=15)
        if rc == 0 and out:
            return True
        rc, out, _ = run_cmd(["security", "find-certificate", "-c", cn, "-a", str(Path.home() / "Library/Keychains/login.keychain-db")], timeout=15)
        return rc == 0 and bool(out)