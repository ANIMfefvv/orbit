"""平台适配层基类：Windows / macOS / Linux 各实现一份系统集成。"""
from __future__ import annotations

import subprocess
from pathlib import Path


class Platform:
    name = "base"

    # ───────── 权限 ─────────
    def is_admin(self) -> bool:
        return False

    # ───────── hosts ─────────
    def hosts_path(self) -> Path:
        return Path("/etc/hosts")

    def can_write_hosts(self) -> bool:
        try:
            with open(self.hosts_path(), "r+b"):
                return True
        except OSError:
            return False

    def read_hosts(self) -> str:
        try:
            return self.hosts_path().read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def write_hosts(self, text: str) -> bool:
        return False

    # ───────── 系统代理 ─────────
    def proxy_snapshot(self) -> dict | None:
        return None

    def proxy_set_pac(self, pac_url: str) -> bool:
        return False

    def proxy_set_system(self, host: str, port: int, override: str | None = None) -> bool:
        return False

    def proxy_restore(self, snap: dict | None) -> bool:
        return False

    def get_override(self) -> str:
        return ""

    def set_override(self, value: str) -> bool:
        return False

    # ───────── 网卡 DNS ─────────
    def dns_snapshot(self) -> list | None:
        return None

    def dns_apply(self, snap: list, server: str = "127.0.0.1", backup: str = "223.5.5.5") -> bool:
        return False

    def dns_restore(self, snap: list) -> bool:
        return False

    # ───────── 私钥保护 ─────────
    def protect_secret(self, data: bytes) -> bytes:
        return b"PLAIN1:" + data

    def unprotect_secret(self, blob: bytes) -> bytes:
        if blob.startswith(b"PLAIN1:"):
            return blob[7:]
        raise ValueError("unknown secret format")

    # ───────── 开机自启 ─────────
    def set_autostart(self, enabled: bool, cmd: str) -> bool:
        return False

    def autostart_enabled(self) -> bool:
        return False

    # ───────── 证书信任 ─────────
    def install_cert(self, cert_path: Path, cn: str) -> bool:
        return False

    def uninstall_cert(self, cn: str, thumbprint: str | None = None) -> bool:
        return False

    def cert_installed(self, cn: str, thumbprint: str | None = None) -> bool:
        return False


def run_cmd(args: list[str], timeout: float = 30.0, check: bool = False) -> tuple[int, str, str]:
    """安全地执行系统命令（不经过 shell 字符串拼接）。"""
    try:
        r = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            errors="replace",
            check=False,
        )
        if check and r.returncode != 0:
            raise OSError(f"command failed ({r.returncode}): {args[:2]}")
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)