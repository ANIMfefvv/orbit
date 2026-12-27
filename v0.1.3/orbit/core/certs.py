"""证书服务：生成根 CA（CN=Orbit，私钥 DPAPI/加密落盘）、按域名签发叶证书、上下游 TLS 上下文。"""
from __future__ import annotations

import datetime as dt
import fnmatch
import ipaddress
import os
import re
import ssl
import threading

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from . import config, logfile
from .platform import get_platform

HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def verify_peer(sslobj, host: str) -> bool:
    """手工校验证书 SAN/CN 是否匹配目标主机名（上游 TLS 用）。"""
    try:
        cert = sslobj.getpeercert()
    except (ValueError, ssl.SSLError):
        return False
    if not cert:
        return False
    host = host.lower().rstrip(".")
    for kind, value in cert.get("subjectAltName", ()):
        if kind == "DNS":
            v = value.lower()
            if v == host:
                return True
            if v.startswith("*.") and fnmatch.fnmatchcase(host, v):
                return True
    for rdn in cert.get("subject", ()):
        for key, value in rdn:
            if key == "commonName" and str(value).lower() == host:
                return True
    return False


def client_context() -> ssl.SSLContext:
    """连接真实 GitHub 时使用的上游 TLS 上下文：校验系统根证书，但主机名校验由 verify_peer 手工做。"""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    try:
        ctx.set_alpn_protocols(["http/1.1"])
    except Exception:
        pass
    return ctx


class CertService:
    def __init__(self, hosts: list[str], patterns: list[str]):
        self.hosts = sorted({h.lower() for h in hosts if h})
        self.patterns = sorted({p.lower() for p in patterns if p})
        self._lock = threading.RLock()
        self._ca_cert: x509.Certificate | None = None
        self._ca_key = None
        self._leaf_cache: dict[str, tuple[bytes, bytes]] = {}
        self._ctx_cache: dict[str, ssl.SSLContext] = {}
        self._runtime_files: list = []

    # ───────── CA ─────────
    def _plat(self):
        return get_platform()

    def ensure_ca(self) -> bool:
        with self._lock:
            if self._ca_cert is not None and self._ca_key is not None:
                return True
            if config.CA_CERT_FILE.exists() and config.CA_KEY_FILE.exists():
                try:
                    cert = x509.load_pem_x509_certificate(config.CA_CERT_FILE.read_bytes())
                    blob = config.CA_KEY_FILE.read_bytes()
                    key_pem = self._plat().unprotect_secret(blob)
                    key = serialization.load_pem_private_key(key_pem, password=None)
                    if cert.not_valid_after_utc - _utcnow() > dt.timedelta(days=config.CA_RENEW_BEFORE_DAYS):
                        self._ca_cert, self._ca_key = cert, key
                        return True
                    logfile.warn("Orbit 根证书即将过期，重新生成", "Certs")
                except Exception as exc:
                    logfile.warn(f"读取现有 CA 失败，将重新生成：{exc}", "Certs")
            self._make_ca()
            return True

    def _make_ca(self) -> None:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orbit")])
        now = _utcnow()
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=config.CA_DAYS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256())
        )
        config.CA_DIR.mkdir(parents=True, exist_ok=True)
        config.CA_CERT_FILE.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        config.CA_KEY_FILE.write_bytes(self._plat().protect_secret(key_pem))
        try:
            os.chmod(config.CA_KEY_FILE, 0o600)
        except OSError:
            pass
        self._ca_cert, self._ca_key = cert, key
        self._ctx_cache.clear()
        self._leaf_cache.clear()
        logfile.info("已生成新的 Orbit 根证书（CN=Orbit）", "Certs")

    def thumbprint(self) -> str:
        self.ensure_ca()
        return self._ca_cert.fingerprint(hashes.SHA1()).hex().upper()

    def sha256_fingerprint(self) -> str:
        self.ensure_ca()
        return self._ca_cert.fingerprint(hashes.SHA256()).hex().upper()

    def cert_path(self):
        self.ensure_ca()
        return config.CA_CERT_FILE

    # ───────── 信任管理 ─────────
    def install_trust(self) -> bool:
        self.ensure_ca()
        ok = self._plat().install_cert(config.CA_CERT_FILE, "Orbit")
        logfile.info("已把 Orbit 根证书加入系统受信任根" if ok else "安装根证书失败", "Certs")
        return bool(ok)

    def uninstall_trust(self) -> bool:
        thumb = None
        try:
            thumb = self.thumbprint()
        except Exception:
            pass
        ok = self._plat().uninstall_cert("Orbit", thumb)
        logfile.info("已卸载 Orbit 根证书" if ok else "卸载根证书失败", "Certs")
        return bool(ok)

    def is_trusted(self) -> bool:
        try:
            self.ensure_ca()
            return bool(self._plat().cert_installed("Orbit", self.thumbprint()))
        except Exception:
            return False

    # ───────── 叶证书 ─────────
    def _is_known(self, host: str) -> bool:
        if host in self.hosts:
            return True
        return any(fnmatch.fnmatchcase(host, pat) for pat in self.patterns)

    def _leaf_names(self, name: str) -> list:
        """返回 SAN 条目列表。name 为 orbit-local 时覆盖全部加速域名。"""
        if name == config.LOCAL_CERT_NAME:
            dns = list(self.hosts) + list(self.patterns) + ["localhost"]
            sans = [x509.DNSName(h) for h in dns]
            sans.append(x509.IPAddress(ipaddress.ip_address("127.0.0.1")))
            return sans
        return [
            x509.DNSName(name),
            x509.DNSName("localhost"),
            x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        ]

    def _make_leaf(self, name: str) -> tuple[bytes, bytes]:
        cached = self._leaf_cache.get(name)
        if cached:
            return cached
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = _utcnow()
        cn = "Orbit Local" if name == config.LOCAL_CERT_NAME else name
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(self._ca_cert.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=config.LEAF_DAYS))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=True,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectAlternativeName(self._leaf_names(name)), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(self._ca_key.public_key()), critical=False)
            .sign(self._ca_key, hashes.SHA256())
        )
        cert_pem = cert.public_bytes(serialization.Encoding.PEM)
        key_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        self._leaf_cache[name] = (cert_pem, key_pem)
        return cert_pem, key_pem

    def _write_runtime(self, name: str, cert_pem: bytes, key_pem: bytes) -> tuple[str, str]:
        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^a-z0-9._-]", "_", name)
        cert_file = config.RUNTIME_DIR / f"{safe}.crt"
        key_file = config.RUNTIME_DIR / f"{safe}.key"
        cert_file.write_bytes(cert_pem)
        key_file.write_bytes(key_pem)
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        self._runtime_files.extend([cert_file, key_file])
        return str(cert_file), str(key_file)

    def context_for(self, host: str | None) -> ssl.SSLContext:
        """为某个 SNI 返回对应的服务端 SSLContext（未知域名用 orbit-local 兜底证书）。"""
        self.ensure_ca()
        h = (host or "").lower().rstrip(".")
        name = h if (h and self._is_known(h)) else config.LOCAL_CERT_NAME
        with self._lock:
            ctx = self._ctx_cache.get(name)
            if ctx is not None:
                return ctx
            cert_pem, key_pem = self._make_leaf(name)
            cert_file, key_file = self._write_runtime(name, cert_pem, key_pem)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(cert_file, key_file)
            try:
                ctx.set_alpn_protocols(["http/1.1"])
            except Exception:
                pass
            self._ctx_cache[name] = ctx
            if len(self._ctx_cache) > 120:
                # 清理非兜底缓存的旧条目
                for k in list(self._ctx_cache.keys()):
                    if k != config.LOCAL_CERT_NAME and len(self._ctx_cache) > 90:
                        self._ctx_cache.pop(k, None)
            return ctx

    def close_runtime(self) -> None:
        """删除 .runtime 中释放出的临时证书/私钥文件（退出前调用）。"""
        for path in self._runtime_files:
            try:
                path.unlink()
            except OSError:
                pass
        self._runtime_files.clear()
        try:
            if config.RUNTIME_DIR.exists() and not any(config.RUNTIME_DIR.iterdir()):
                config.RUNTIME_DIR.rmdir()
        except OSError:
            pass