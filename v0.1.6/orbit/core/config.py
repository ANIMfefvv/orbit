"""Orbit 全局常量、路径与默认域名目录。

本模块只放“不变的东西”：版本、目录、端口、超时、默认域名表。
可变的用户配置在 settings.json / projects.json，由 settings.py / projects.py 管理。
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

VERSION = "0.1.6"
APP_NAME = "Orbit"
APP_TITLE = "Orbit 轨道"
REPO_URL = "https://github.com/ANIMfefvv/orbit"


# ────────────────────────────── 路径 ──────────────────────────────
def app_dir() -> Path:
    """程序所在目录：打包后是 exe 所在目录，源码运行是 v0.1.6/。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    # v0.1.6/orbit/core/config.py -> parents[2] == v0.1.6
    return Path(__file__).resolve().parents[2]


def _state_home() -> Path:
    override = os.environ.get("ORBIT_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return app_dir() / "orbit-data"


HOME_DIR = _state_home()
USAGE_FILE = HOME_DIR / "usage.json"
ENDPOINTS_FILE = HOME_DIR / "endpoints.json"
LOG_FILE = HOME_DIR / "orbit.log"
SETTINGS_FILE = HOME_DIR / "settings.json"
PROJECTS_FILE = HOME_DIR / "projects.json"
STATE_FILE = HOME_DIR / "state.json"
ACHIEVEMENTS_FILE = HOME_DIR / "achiev_state.json"
TOOLS_FILE = HOME_DIR / "tools.json"
PET_FILE = HOME_DIR / "pet.json"
LINE_POOL_FILE = HOME_DIR / "line_pool.json"

CA_DIR = HOME_DIR / "cacert"
CA_CERT_FILE = CA_DIR / "orbit.crt"
CA_KEY_FILE = CA_DIR / "orbit.key.enc"
LEAF_DIR = CA_DIR / "leaf"
RUNTIME_DIR = CA_DIR / ".runtime"

CA_SUBJECT = "CN=Orbit"
CA_DAYS = 3650
LEAF_DAYS = 365
CA_RENEW_BEFORE_DAYS = 30
LOCAL_CERT_NAME = "orbit-local"

SETTINGS_VERSION = 1
PROJECTS_VERSION = 1

# ────────────────────────────── 端口 ──────────────────────────────
HTTPS_PORT_BASE = 443
HTTP_PORT_BASE = 80
GIT_PORT_BASE = 9418
SSH_PORT_BASE = 22
PROXY_PORT_BASE = 38457
API_PORT_BASE = 38458
BIND_HOST = "127.0.0.1"
PAC_PATH = "/proxy.pac"
HTTP_TO_HTTPS = False

# ────────────────────────────── 协议/缓冲 ──────────────────────────────
MAX_HEADER = 65536
BUF_SIZE = 131072
WRITE_BATCH = 262144
CLIENT_IDLE_TIMEOUT = 120.0
HEAD_TIMEOUT = 30.0

# ────────────────────────────── 超时 ──────────────────────────────
CONNECT_TIMEOUT = 8.0
SPEED_CONNECT_TIMEOUT = 5.0
DNS_RESOLVE_TIMEOUT = 4.0
TLS_HANDSHAKE_TIMEOUT = 10.0
RESPONSE_HEAD_TIMEOUT = 30.0
UPSTREAM_PROXY_TIMEOUT = 8.0

# ────────────────────────────── 解析/测速 ──────────────────────────────
MAX_IP_COUNT = 3
MAX_CANDIDATES = 8
MAX_MEASURE_CANDIDATES = 12
TLS_PROBE = True
TLS_PROBE_LIMIT = 3
DOMAIN_ADDRESS_TTL = 600.0
DNS_TTL_MIN = 30.0
DNS_TTL_MAX = 600.0
DNS_EMPTY_TTL = 2.0
REFRESH_INTERVAL = 30.0
REFRESH_PAUSE = 1.0
MEASURE_CONCURRENCY = 12

DEFAULT_DNS_SERVERS = (
    "https://doh.pub/dns-query",
    "https://dns.alidns.com/dns-query",
    "https://dns.google/dns-query",
    "223.5.5.5",
    "119.29.29.29",
)
DNS_FALLBACK_SYSTEM = True
DNS_CHECK = False

# ────────────────────────────── 连接池 / 重试 / 对冲 ──────────────────────────────
POOL = True
POOL_TTL = 45.0
POOL_PER_HOST = 2
POOL_TOTAL = 40
POOL_MAX_REQUESTS = 100
POOL_MAX_AGE = 300.0
PREFETCH = True
RETRY_ATTEMPTS = 2
RETRY_BUDGET = 20.0
MAX_REPLAY_BODY = 65536
STREAM_REPLAY_MAX = 8 * 1024 * 1024
BUFFER_RESPONSE_MAX = 65536
HEDGE = True
HEDGE_DELAY = 0.3
HEDGE_WIDTH = 2
HEDGE_RESPONSE = False
HEDGE_RESPONSE_DELAY = 0.8
FAILURE_COOLDOWN = 30.0
FAILURE_COOLDOWN_MAX = 300.0
KICK_REFRESH_MIN_INTERVAL = 10.0

# ────────────────────────────── SSH 回退 ──────────────────────────────
SSH_FALLBACK = True
SSH_HEDGE_DELAY = 0.5
SSH_FALLBACK_HOST = "ssh.github.com"
SSH_FALLBACK_PORT = 443
SSH_PASSTHROUGH = "ssh.github.com"

# ────────────────────────────── 杂项 ──────────────────────────────
MODE = "auto"
LOG_LEVEL = "Info"
LOG_MAX_BYTES = 1024 * 1024
IPV6 = "auto"
UPSTREAM_PROXY = ""
SOCKET_BUFFER = 0

# hosts 块标记
HOSTS_BEGIN = "# orbit begin"
HOSTS_END = "# orbit end"
HOSTS_SAVED_PREFIX = "# orbit: "
HOSTS_BLOCK_HEADER = "# Orbit 轨道：GitHub 加速（程序自动写入，请勿手动修改本块）"


# ────────────────────────────── 域名目录 ──────────────────────────────
@dataclass(frozen=True)
class DomainRule:
    """单个域名的连接策略。"""

    tls_sni: object = True  # True=用域名，False=不带 SNI，str=用指定 SNI
    ignore_cert: bool = False  # 放行证书域名不符
    forward: str = ""  # "host:port" 转发到别的目标
    ip: str = ""  # 固定 IP
    port: int = 0  # 自定义端口（0=默认）
    status: int = 0  # 自定义响应状态码（0=不启用）
    body: str = ""  # 自定义响应体
    note: str = ""


DEFAULT_RULE = DomainRule()
DOMAIN_RULES: dict[str, DomainRule] = {
    "github.com": DomainRule(tls_sni=False),
}

# v0.1.6：允许「跨域名借道」的主机名。它们和 github.com 共用 GitHub 的 Fastly Anycast 入口，
# 同一条线路 IP 往往能同时服务这些主机名（证书校验会兜底：证书不匹配目标域名的边缘会被自动跳过）。
# 不在这里的域名（如 github.githubassets.com、ghcr.io、S3 直链）只能用自己的线路，避免把页面引到错误边缘。
BORROW_HOSTS: tuple[str, ...] = (
    "www.github.com",
    "api.github.com",
    "codeload.github.com",
    "gist.github.com",
    "uploads.github.com",
    "avatars.githubusercontent.com",
    "camo.githubusercontent.com",
    "favicons.githubusercontent.com",
    "raw.githubusercontent.com",
    "gist.githubusercontent.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "media.githubusercontent.com",
    "user-images.githubusercontent.com",
    "private-user-images.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "github-registry-files.githubusercontent.com",
)

DOMAIN_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "网页与 API",
        (
            "github.com",
            "www.github.com",
            "api.github.com",
            "gist.github.com",
            "uploads.github.com",
            "githubstatus.com",
            "central.github.com",
            "desktop.github.com",
            "vscode-auth.github.com",
            "alive.github.com",
            "github.dev",
        ),
    ),
    (
        "静态资源",
        (
            "github.githubassets.com",
            "avatars.githubusercontent.com",
            "camo.githubusercontent.com",
            "favicons.githubusercontent.com",
            "collector.github.com",
            "user-images.githubusercontent.com",
            "private-user-images.githubusercontent.com",
        ),
    ),
    (
        "代码与下载",
        (
            "raw.githubusercontent.com",
            "gist.githubusercontent.com",
            "codeload.github.com",
            "objects.githubusercontent.com",
            "media.githubusercontent.com",
            "release-assets.githubusercontent.com",
            "github-releases.githubusercontent.com",
            "github-registry-files.githubusercontent.com",
        ),
    ),
    (
        "包仓库",
        (
            "ghcr.io",
            "npm.pkg.github.com",
            "maven.pkg.github.com",
            "pkg-containers.githubusercontent.com",
        ),
    ),
    (
        "CI 与 Copilot",
        (
            "pipelines.actions.githubusercontent.com",
            "api.githubcopilot.com",
            "copilot-proxy.githubusercontent.com",
        ),
    ),
    (
        "旧版 Release 直链",
        (
            "github-cloud.s3.amazonaws.com",
            "github-production-release-asset-2e65be.s3.amazonaws.com",
            "github-production-user-asset-6210df.s3.amazonaws.com",
            "github-production-repository-file-5c1aeb.s3.amazonaws.com",
        ),
    ),
    (
        "通配域名（仅 DNS 拦截 / 代理模式生效）",
        (
            "*.github.com",
            "*.githubusercontent.com",
            "*.githubassets.com",
            "*.github.io",
            "*.githubapp.com",
            "*.githubcopilot.com",
            "*.app.github.dev",
        ),
    ),
)

# 核心域名（启动预热与预连接用）
CORE_DOMAINS: tuple[str, ...] = ("github.com", "api.github.com", "github.githubassets.com", "raw.githubusercontent.com")

# DoH / 明文 DNS 常量（dnsclient 用）
PLAIN_DNS_SERVERS: tuple[str, ...] = (
    "223.5.5.5",
    "119.29.29.29",
    "114.114.114.114",
    "223.6.6.6",
    "120.53.53.53",
    "180.76.76.76",
)
DOH_BOOTSTRAP: dict[str, tuple[str, ...]] = {
    "doh.pub": ("1.12.12.12", "120.53.53.53"),
    "dns.alidns.com": ("223.5.5.5", "223.6.6.6"),
    "dns.google": ("8.8.8.8", "8.8.4.4"),
    "cloudflare-dns.com": ("1.1.1.1", "1.0.0.1"),
    "dns.cloudflare.com": ("1.1.1.1", "1.0.0.1"),
}
DNS_JSON_PATHS: dict[str, str] = {
    "dns.alidns.com": "/resolve",
    "dns.google": "/resolve",
    "cloudflare-dns.com": "/resolve",
}