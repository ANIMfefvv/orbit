"""Windows 平台实现：hosts、WinINET 代理、网卡 DNS（PowerShell）、DPAPI、Run 自启、certutil 证书。"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time
import winreg
from pathlib import Path

from .base import Platform, run_cmd

INTERNET_SETTINGS = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "Orbit"
INTERNET_OPTION_SETTINGS_CHANGED = 39
INTERNET_OPTION_REFRESH = 37


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _load_win_dlls():
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    shell32 = ctypes.windll.shell32
    wininet = ctypes.windll.wininet
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wt.LPCWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wt.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wt.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.GetLastError.restype = wt.DWORD
    shell32.IsUserAnAdmin.restype = wt.BOOL
    return crypt32, kernel32, shell32, wininet


class WinPlatform(Platform):
    name = "windows"

    def __init__(self):
        try:
            self._crypt32, self._kernel32, self._shell32, self._wininet = _load_win_dlls()
        except Exception:  # pragma: no cover
            self._crypt32 = self._kernel32 = self._shell32 = self._wininet = None

    # ───────── 权限 ─────────
    def is_admin(self) -> bool:
        try:
            return bool(self._shell32.IsUserAnAdmin())
        except Exception:
            return False

    def relaunch_as_admin(self, args: list[str]) -> bool:
        """用 UAC 提权重新启动当前程序（用于需要写 hosts / 改网卡 DNS 的场景）。"""
        try:
            exe = sys.executable
            params = subprocess.list2cmdline(args)
            rc = self._shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
            return int(rc or 0) > 32
        except Exception:
            return False

    # ───────── hosts ─────────
    def hosts_path(self) -> Path:
        root = os.environ.get("SystemRoot", r"C:\Windows")
        return Path(root) / "System32" / "drivers" / "etc" / "hosts"

    def can_write_hosts(self) -> bool:
        try:
            with open(self.hosts_path(), "r+b"):
                return True
        except OSError:
            return False

    def write_hosts(self, text: str) -> bool:
        try:
            path = self.hosts_path()
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            return True
        except OSError:
            return False

    # ───────── 系统代理（WinINET 注册表） ─────────
    def _reg_get(self, name: str):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS, 0, winreg.KEY_READ) as key:
                try:
                    value, _type = winreg.QueryValueEx(key, name)
                    return value
                except FileNotFoundError:
                    return None
        except OSError:
            return None

    def _reg_set(self, name: str, value) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS, 0, winreg.KEY_SET_VALUE) as key:
                if value is None:
                    try:
                        winreg.DeleteValue(key, name)
                    except FileNotFoundError:
                        pass
                else:
                    typ = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
                    winreg.SetValueEx(key, name, 0, typ, value)
            return True
        except OSError:
            return False

    def _notify_proxy(self) -> None:
        try:
            self._wininet.InternetSetOptionW(0, INTERNET_OPTION_SETTINGS_CHANGED, 0, 0)
            self._wininet.InternetSetOptionW(0, INTERNET_OPTION_REFRESH, 0, 0)
        except Exception:
            pass

    def proxy_snapshot(self) -> dict | None:
        return {
            "ProxyEnable": self._reg_get("ProxyEnable"),
            "ProxyServer": self._reg_get("ProxyServer"),
            "ProxyOverride": self._reg_get("ProxyOverride"),
            "AutoConfigURL": self._reg_get("AutoConfigURL"),
        }

    def proxy_set_pac(self, pac_url: str) -> bool:
        ok = self._reg_set("AutoConfigURL", pac_url) and self._reg_set("ProxyEnable", 0) and self._reg_set("ProxyServer", None)
        self._notify_proxy()
        return bool(ok)

    def proxy_set_system(self, host: str, port: int, override: str | None = None) -> bool:
        ok = self._reg_set("AutoConfigURL", None) and self._reg_set("ProxyEnable", 1) and self._reg_set("ProxyServer", f"{host}:{port}")
        if override is not None:
            ok = self._reg_set("ProxyOverride", override) and ok
        self._notify_proxy()
        return bool(ok)

    def proxy_restore(self, snap: dict | None) -> bool:
        if not snap:
            return True
        ok = True
        for name in ("ProxyEnable", "ProxyServer", "ProxyOverride", "AutoConfigURL"):
            ok = self._reg_set(name, snap.get(name)) and ok
        self._notify_proxy()
        return ok

    def get_override(self) -> str:
        return str(self._reg_get("ProxyOverride") or "")

    def set_override(self, value: str) -> bool:
        ok = self._reg_set("ProxyOverride", value if value else None)
        self._notify_proxy()
        return ok

    # ───────── 网卡 DNS（PowerShell） ─────────
    @staticmethod
    def _ps(script: str, timeout: float = 45.0) -> tuple[int, str, str]:
        return run_cmd(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                script,
            ],
            timeout=timeout,
        )

    def dns_snapshot(self) -> list | None:
        script = (
            "Get-DnsClientServerAddress -AddressFamily IPv4,IPv6 | "
            "Select-Object InterfaceIndex,InterfaceAlias,AddressFamily,ServerAddresses | "
            "ConvertTo-Json -Compress"
        )
        rc, out, _ = self._ps(script, timeout=30)
        if rc != 0 or not out.strip():
            return None
        try:
            data = json.loads(out)
        except ValueError:
            return None
        rows = data if isinstance(data, list) else [data]
        snap: list[dict] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            alias = str(row.get("InterfaceAlias") or "")
            if "loopback" in alias.lower():
                continue
            addrs = row.get("ServerAddresses") or []
            if isinstance(addrs, str):
                addrs = [addrs]
            snap.append(
                {
                    "index": int(row.get("InterfaceIndex") or 0),
                    "alias": alias,
                    "family": int(row.get("AddressFamily") or 0),
                    "servers": [str(a) for a in addrs if str(a)],
                }
            )
        return snap or None

    @staticmethod
    def _ps_list(values: list[str]) -> str:
        return ",".join("'" + str(v).replace("'", "''") + "'" for v in values)

    def dns_apply(self, snap: list, server: str = "127.0.0.1", backup: str = "223.5.5.5") -> bool:
        if not snap:
            return False
        cmds = ["$ErrorActionPreference='Stop'"]
        for row in snap:
            idx = int(row.get("index") or 0)
            fam = int(row.get("family") or 0)
            if not idx:
                continue
            if fam == 2:  # IPv4
                cmds.append(
                    f"Set-DnsClientServerAddress -InterfaceIndex {idx} -ServerAddresses @({self._ps_list([server, backup])})"
                )
            elif fam == 23:  # IPv6
                cmds.append(
                    f"Set-DnsClientServerAddress -InterfaceIndex {idx} -ServerAddresses @({self._ps_list(['::1', '2400:3200::1'])})"
                )
        rc, _, _ = self._ps("; ".join(cmds), timeout=45)
        try:
            run_cmd(["ipconfig", "/flushdns"], timeout=15)
        except Exception:
            pass
        return rc == 0

    def dns_restore(self, snap: list) -> bool:
        if not snap:
            return True
        cmds = ["$ErrorActionPreference='Stop'"]
        for row in snap:
            idx = int(row.get("index") or 0)
            if not idx:
                continue
            servers = [str(s) for s in (row.get("servers") or []) if str(s)]
            if servers:
                cmds.append(f"Set-DnsClientServerAddress -InterfaceIndex {idx} -ServerAddresses @({self._ps_list(servers)})")
            else:
                cmds.append(f"Set-DnsClientServerAddress -InterfaceIndex {idx} -ResetServerAddresses")
        rc, _, _ = self._ps("; ".join(cmds), timeout=45)
        try:
            run_cmd(["ipconfig", "/flushdns"], timeout=15)
        except Exception:
            pass
        return rc == 0

    # ───────── 私钥保护（DPAPI，仅当前用户可解密） ─────────
    def protect_secret(self, data: bytes) -> bytes:
        data = bytes(data)
        if not data:
            return b"DPAPI1:"
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _DataBlob()
        ok = self._crypt32.CryptProtectData(ctypes.byref(blob_in), "Orbit", None, None, None, 0x1, ctypes.byref(blob_out))
        if not ok:
            raise OSError(f"DPAPI protect failed: {self._kernel32.GetLastError()}")
        try:
            out = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            self._kernel32.LocalFree(blob_out.pbData)
        return b"DPAPI1:" + out

    def unprotect_secret(self, blob: bytes) -> bytes:
        if blob.startswith(b"PLAIN1:"):
            return blob[7:]
        if not blob.startswith(b"DPAPI1:"):
            raise ValueError("unknown secret format")
        data = blob[7:]
        if not data:
            return b""
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _DataBlob()
        ok = self._crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out))
        if not ok:
            raise OSError(f"DPAPI unprotect failed: {self._kernel32.GetLastError()}")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            self._kernel32.LocalFree(blob_out.pbData)

    # ───────── 开机自启（HKCU Run） ─────────
    def set_autostart(self, enabled: bool, cmd: str) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                if enabled:
                    winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, AUTOSTART_NAME)
                    except FileNotFoundError:
                        pass
            return True
        except OSError:
            return False

    def autostart_enabled(self) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
                try:
                    winreg.QueryValueEx(key, AUTOSTART_NAME)
                    return True
                except FileNotFoundError:
                    return False
        except OSError:
            return False

    # ───────── 证书信任（本机 Root 写注册表 / 当前用户 certutil，验证用注册表） ─────────
    ROOT_KEY = r"Software\Microsoft\SystemCertificates\Root\Certificates"

    @staticmethod
    def _cert_der(cert_path: Path) -> bytes:
        import base64
        import re
        import ssl as _ssl

        text = Path(cert_path).read_text(encoding="utf-8", errors="ignore")
        if "BEGIN CERTIFICATE" in text:
            return _ssl.PEM_cert_to_DER_cert(text)
        m = re.search(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", text, re.S)
        if not m:
            raise ValueError("证书文件不是 PEM 格式")
        return base64.b64decode(re.sub(r"\s+", "", m.group(1)))

    @classmethod
    def _cert_blob(cls, der: bytes) -> bytes:
        """构造 Windows 注册表存储的证书 Blob（[MS-GPEF] 风格：[属性区…] + 0x20 头 + DER）。"""
        import hashlib
        import struct

        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        from cryptography.x509.oid import ExtensionOID

        cert = x509.load_der_x509_certificate(der)
        props: list[tuple[int, bytes]] = []
        try:
            pk = cert.public_key()
            if hasattr(pk, "key_size") and pk.key_size:
                props.append((0x5C, struct.pack("<I", int(pk.key_size))))
            try:
                pkcs1 = pk.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.PKCS1)
                props.append((0x19, hashlib.md5(pkcs1).digest()))
            except Exception:
                pass
        except Exception:
            pass
        props.append((0x0F, hashlib.sha256(cert.tbs_certificate_bytes).digest()))
        sha1 = hashlib.sha1(der).digest()
        props.append((0x03, sha1))
        try:
            ski = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER).value.digest
            props.append((0x14, ski))
        except Exception:
            pass
        props.append((0x04, hashlib.md5(der).digest()))
        out = b"".join(struct.pack("<III", pid, 1, len(data)) + data for pid, data in props)
        return out + struct.pack("<III", 0x20, 1, len(der)) + der

    def _reg_has_cert(self, hive, thumb: str) -> bool:
        try:
            with winreg.OpenKey(hive, self.ROOT_KEY + "\\" + thumb.upper(), 0, winreg.KEY_READ):
                return True
        except OSError:
            return False

    def install_cert(self, cert_path: Path, cn: str) -> bool:
        import hashlib

        try:
            der = self._cert_der(cert_path)
            thumb = hashlib.sha1(der).hexdigest().upper()
        except Exception:
            return False
        # 1) 管理员：直接写本机 Root（Windows 文档说明写 HKLM Root 注册表即可生效）
        if self.is_admin():
            try:
                blob = self._cert_blob(der)
                with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, self.ROOT_KEY + "\\" + thumb, 0, winreg.KEY_WRITE) as key:
                    winreg.SetValueEx(key, "Blob", 0, winreg.REG_BINARY, blob)
                if self._reg_has_cert(winreg.HKEY_LOCAL_MACHINE, thumb):
                    return True
            except OSError:
                pass
        # 2) 普通用户：certutil 加到当前用户 Root（会弹一次 Windows 确认框，需要交互桌面）
        try:
            timeout = float(os.environ.get("ORBIT_CERT_TIMEOUT", "180"))
        except ValueError:
            timeout = 180.0
        if os.environ.get("ORBIT_SKIP_TRUST_INSTALL"):
            return self._reg_has_cert(winreg.HKEY_CURRENT_USER, thumb)
        rc, _, _ = run_cmd(["certutil", "-user", "-addstore", "-f", "Root", str(cert_path)], timeout=timeout)
        if rc == 0 and self._reg_has_cert(winreg.HKEY_CURRENT_USER, thumb):
            return True
        return self._reg_has_cert(winreg.HKEY_CURRENT_USER, thumb)

    def uninstall_cert(self, cn: str, thumbprint: str | None = None) -> bool:
        ok = False
        if thumbprint:
            ok = self._reg_has_cert(winreg.HKEY_CURRENT_USER, thumbprint)
        if ok:
            self._certutil("-user", "-delstore", "Root", thumbprint or cn)
            if self.is_admin():
                self._certutil("-delstore", "Root", thumbprint or cn)
            return not self._reg_has_cert(winreg.HKEY_CURRENT_USER, thumbprint) and not self._reg_has_cert(winreg.HKEY_LOCAL_MACHINE, thumbprint)
        target = thumbprint or cn
        ok = self._certutil("-user", "-delstore", "Root", target)
        if not ok:
            ok = self._certutil("-delstore", "Root", target)
        return ok

    def cert_installed(self, cn: str, thumbprint: str | None = None) -> bool:
        if thumbprint:
            return self._reg_has_cert(winreg.HKEY_CURRENT_USER, thumbprint) or self._reg_has_cert(winreg.HKEY_LOCAL_MACHINE, thumbprint)
        return self._certutil("-user", "-verifystore", "Root", cn)

    @staticmethod
    def _certutil(*args: str) -> bool:
        """静默调用 certutil（不闪黑框），返回是否成功。"""
        try:
            rc, _, _ = run_cmd(["certutil", *args], timeout=60)
            return rc == 0
        except Exception:
            return False


def _new_id() -> str:  # pragma: no cover - 供调试
    return str(int(time.time()))