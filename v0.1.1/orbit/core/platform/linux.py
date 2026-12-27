"""Linux 平台实现：hosts、GNOME gsettings 代理、resolvectl DNS、XDG 自启、update-ca-certificates。

说明：本模块按 Linux 常见工具规范实现，但开发机为 Windows，尚未在真机验证。
"""
from __future__ import annotations

import os
import shlex
import shutil
import tempfile
from pathlib import Path

from .base import Platform, run_cmd

CA_TARGET = Path("/usr/local/share/ca-certificates/orbit.crt")
AUTOSTART_FILE = Path.home() / ".config" / "autostart" / "orbit.desktop"


class LinuxPlatform(Platform):
    name = "linux"

    def is_admin(self) -> bool:
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False

    @staticmethod
    def _root_cmd(args: list[str]) -> bool:
        """以 root 执行：已是 root 直接跑，否则 pkexec。"""
        if os.geteuid() == 0:
            rc, _, _ = run_cmd(args, timeout=60)
            return rc == 0
        if shutil.which("pkexec"):
            rc, _, _ = run_cmd(["pkexec", *args], timeout=60)
            return rc == 0
        return False

    # ───────── hosts ─────────
    def hosts_path(self) -> Path:
        return Path("/etc/hosts")

    def write_hosts(self, text: str) -> bool:
        try:
            with open(self.hosts_path(), "w", encoding="utf-8") as fh:
                fh.write(text)
            return True
        except OSError:
            tmp = Path(tempfile.mkstemp(prefix="orbit-hosts-", suffix=".txt")[1])
            try:
                tmp.write_text(text, encoding="utf-8")
                return self._root_cmd(["cp", str(tmp), "/etc/hosts"])
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    # ───────── 系统代理（GNOME gsettings；无 gsettings 返回 False） ─────────
    @staticmethod
    def _gsettings(*args: str) -> tuple[int, str, str]:
        if not shutil.which("gsettings"):
            return 127, "", "gsettings not found"
        return run_cmd(["gsettings", *args], timeout=10)

    def proxy_snapshot(self) -> dict | None:
        rc, mode, _ = self._gsettings("get", "org.gnome.system.proxy", "mode")
        if rc != 0:
            return None
        _, url, _ = self._gsettings("get", "org.gnome.system.proxy", "autoconfig-url")
        _, host, _ = self._gsettings("get", "org.gnome.system.proxy.http", "host")
        _, port, _ = self._gsettings("get", "org.gnome.system.proxy.http", "port")
        return {"mode": mode.strip(), "autoconfig-url": url.strip(), "http.host": host.strip(), "http.port": port.strip()}

    def proxy_set_pac(self, pac_url: str) -> bool:
        if self.proxy_snapshot() is None:
            return False
        self._gsettings("set", "org.gnome.system.proxy", "autoconfig-url", f"'{pac_url}'")
        rc, _, _ = self._gsettings("set", "org.gnome.system.proxy", "mode", "'auto'")
        return rc == 0

    def proxy_set_system(self, host: str, port: int, override: str | None = None) -> bool:
        if self.proxy_snapshot() is None:
            return False
        self._gsettings("set", "org.gnome.system.proxy.http", "host", f"'{host}'")
        self._gsettings("set", "org.gnome.system.proxy.http", "port", str(int(port)))
        self._gsettings("set", "org.gnome.system.proxy.https", "host", f"'{host}'")
        self._gsettings("set", "org.gnome.system.proxy.https", "port", str(int(port)))
        rc, _, _ = self._gsettings("set", "org.gnome.system.proxy", "mode", "'manual'")
        return rc == 0

    def proxy_restore(self, snap: dict | None) -> bool:
        if not snap:
            return True
        if self.proxy_snapshot() is None:
            return True
        self._gsettings("set", "org.gnome.system.proxy", "autoconfig-url", snap.get("autoconfig-url", "''"))
        self._gsettings("set", "org.gnome.system.proxy.http", "host", snap.get("http.host", "''"))
        self._gsettings("set", "org.gnome.system.proxy.http", "port", snap.get("http.port", "0"))
        self._gsettings("set", "org.gnome.system.proxy", "mode", snap.get("mode", "'none'"))
        return True

    # ───────── 网卡 DNS（resolvectl） ─────────
    @staticmethod
    def _default_link() -> str | None:
        rc, out, _ = run_cmd(["ip", "route", "show", "default"], timeout=10)
        if rc != 0 or not out:
            return None
        parts = out.split()
        if "dev" in parts:
            idx = parts.index("dev")
            if idx + 1 < len(parts):
                return parts[idx + 1]
        return None

    def dns_snapshot(self) -> list | None:
        if not shutil.which("resolvectl"):
            return None
        link = self._default_link()
        if not link:
            return None
        rc, out, _ = run_cmd(["resolvectl", "dns", link], timeout=10)
        if rc != 0:
            return None
        servers = [s for s in out.split(":", 1)[-1].split() if s and not s.startswith("(")]
        return [{"link": link, "servers": servers}]

    def dns_apply(self, snap: list, server: str = "127.0.0.1", backup: str = "223.5.5.5") -> bool:
        if not snap:
            return False
        link = snap[0].get("link")
        if not link:
            return False
        return self._root_cmd(["resolvectl", "dns", str(link), server, backup])

    def dns_restore(self, snap: list) -> bool:
        if not snap:
            return True
        link = snap[0].get("link")
        if not link:
            return True
        servers = snap[0].get("servers") or []
        if servers:
            return self._root_cmd(["resolvectl", "dns", str(link), *servers])
        return self._root_cmd(["resolvectl", "revert", str(link)])

    # ───────── 开机自启（XDG autostart） ─────────
    def set_autostart(self, enabled: bool, cmd: str) -> bool:
        try:
            if enabled:
                AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
                AUTOSTART_FILE.write_text(
                    "[Desktop Entry]\nType=Application\nName=Orbit\nComment=Orbit 轨道\n"
                    f"Exec={cmd}\nTerminal=false\nX-GNOME-Autostart-enabled=true\n",
                    encoding="utf-8",
                )
            elif AUTOSTART_FILE.exists():
                AUTOSTART_FILE.unlink()
            return True
        except OSError:
            return False

    def autostart_enabled(self) -> bool:
        return AUTOSTART_FILE.exists()

    # ───────── 证书信任 ─────────
    def install_cert(self, cert_path: Path, cn: str) -> bool:
        if not self._root_cmd(["cp", str(cert_path), str(CA_TARGET)]):
            return False
        self._root_cmd(["update-ca-certificates"])
        if shutil.which("certutil") and self._root_cmd(["certutil", "-A", "-d", "sql:" + str(Path.home() / ".pki/nssdb"), "-t", "C,,", "-n", "Orbit", "-i", str(CA_TARGET)]):
            pass
        return True

    def uninstall_cert(self, cn: str, thumbprint: str | None = None) -> bool:
        ok = True
        if CA_TARGET.exists():
            ok = self._root_cmd(["rm", "-f", str(CA_TARGET)])
            self._root_cmd(["update-ca-certificates"])
        if shutil.which("certutil"):
            self._root_cmd(["certutil", "-D", "-d", "sql:" + str(Path.home() / ".pki/nssdb"), "-n", "Orbit"])
        return ok

    def cert_installed(self, cn: str, thumbprint: str | None = None) -> bool:
        return CA_TARGET.exists()