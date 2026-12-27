"""settings.json 的读写、校验与默认值。

Settings 是一个 dict 子类，支持 s.mode / s["mode"] 两种访问方式。
"""
from __future__ import annotations

import json
import os
import secrets
from typing import Any

from . import config

MODES = ("auto", "hosts", "dns", "pac", "system", "proxy")
LOG_LEVELS = ("Debug", "Info", "Warn", "Error")
THEMES = ("system", "light", "dark")
PET_SIZES = ("s", "m", "l")
IPV6_MODES = ("auto", "on", "off")

DEFAULTS: dict[str, Any] = {
    "mode": "auto",
    "dns_servers": list(config.DEFAULT_DNS_SERVERS),
    "dns_fallback": True,
    "max_candidates": config.MAX_CANDIDATES,
    "measure_concurrency": config.MEASURE_CONCURRENCY,
    "connect_timeout": config.CONNECT_TIMEOUT,
    "speed_timeout": config.SPEED_CONNECT_TIMEOUT,
    "refresh_interval": config.REFRESH_INTERVAL,
    "max_latency_ms": 150,
    "retry_attempts": config.RETRY_ATTEMPTS,
    "retry_non_idempotent": True,
    "retry_budget": config.RETRY_BUDGET,
    "hedge": config.HEDGE,
    "hedge_response": config.HEDGE_RESPONSE,
    "buffer_response_kb": 64,
    "failure_cooldown": config.FAILURE_COOLDOWN,
    "max_replay_kb": 64,
    "response_timeout": config.RESPONSE_HEAD_TIMEOUT,
    "pool": config.POOL,
    "ssh_fallback": config.SSH_FALLBACK,
    "tls_probe": config.TLS_PROBE,
    "ipv6": "auto",
    "upstream_proxy": "",
    "pool_max_requests": config.POOL_MAX_REQUESTS,
    "pool_max_age": config.POOL_MAX_AGE,
    "http_to_https": config.HTTP_TO_HTTPS,
    "log_level": "Info",
    "theme": "system",
    "autostart": False,
    "pet_enabled": True,
    "pet_size": "m",
    "pet_tts": False,
    "api_enabled": True,
    "api_port": config.API_PORT_BASE,
    "api_token": "",
    "custom_lines": [],
    "window_geometry": "",
    "pet_pos": "",
    "pet_hidden": False,
    "tray_hint_shown": False,
    "version": config.SETTINGS_VERSION,
}

BOUNDS: dict[str, tuple[float, float]] = {
    "max_candidates": (1, 24),
    "measure_concurrency": (1, 32),
    "connect_timeout": (2.0, 30.0),
    "speed_timeout": (1.0, 20.0),
    "refresh_interval": (10.0, 600.0),
    "max_latency_ms": (20, 2000),
    "retry_attempts": (0, 5),
    "retry_budget": (5.0, 60.0),
    "buffer_response_kb": (8, 1024),
    "failure_cooldown": (5.0, 300.0),
    "max_replay_kb": (8, 1024),
    "response_timeout": (5.0, 300.0),
    "pool_max_requests": (10, 1000),
    "pool_max_age": (30.0, 3600.0),
    "api_port": (1024, 65535),
}
ENUMS: dict[str, tuple[str, ...]] = {
    "mode": MODES,
    "log_level": LOG_LEVELS,
    "theme": THEMES,
    "pet_size": PET_SIZES,
    "ipv6": IPV6_MODES,
}


class Settings(dict):
    """支持属性访问的设置字典。"""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:  # pragma: no cover
            raise AttributeError(name) from exc

    def __setattr__(self, name: str, value: Any) -> None:
        self[name] = value


def _coerce(key: str, value: Any, default: Any) -> Any:
    try:
        if isinstance(default, bool):
            return bool(value)
        if isinstance(default, int):
            value = int(float(value))
        elif isinstance(default, float):
            value = float(value)
        elif isinstance(default, str):
            return str(value)
        elif isinstance(default, list):
            return value if isinstance(value, list) else list(default)
    except (TypeError, ValueError):
        return default
    if key in BOUNDS and isinstance(value, (int, float)):
        lo, hi = BOUNDS[key]
        value = max(lo, min(hi, value))
    if key in ENUMS and value not in ENUMS[key]:
        return default
    return value


def _sanitize(raw: dict) -> Settings:
    out = Settings()
    for key, default in DEFAULTS.items():
        out[key] = _coerce(key, raw.get(key, default), default) if key in raw else _copy(default)
    # 字符串清理
    out["upstream_proxy"] = str(out["upstream_proxy"]).strip()
    if out["upstream_proxy"] and not out["upstream_proxy"].lower().startswith(
        ("http://", "https://", "socks4://", "socks5://")
    ):
        out["upstream_proxy"] = ""
    servers = [str(s).strip() for s in out.get("dns_servers") or [] if str(s).strip()]
    out["dns_servers"] = servers or list(config.DEFAULT_DNS_SERVERS)
    if not str(out.get("api_token") or ""):
        out["api_token"] = secrets.token_hex(16)
    lines = []
    for ln in out.get("custom_lines") or []:
        if not isinstance(ln, dict):
            continue
        host = str(ln.get("host") or "").strip()
        if not host:
            continue
        kind = ln.get("kind") if ln.get("kind") in ("ip", "domain", "socks", "http") else "ip"
        try:
            port = int(ln.get("port") or (443 if kind in ("ip", "domain") else 1080))
        except (TypeError, ValueError):
            port = 443
        lines.append(
            {
                "id": str(ln.get("id") or _new_id()),
                "name": str(ln.get("name") or host),
                "kind": kind,
                "host": host,
                "port": port,
                "note": str(ln.get("note") or ""),
                "enabled": bool(ln.get("enabled", True)),
            }
        )
    out["custom_lines"] = lines
    out["version"] = config.SETTINGS_VERSION
    return out


def _copy(value: Any) -> Any:
    return list(value) if isinstance(value, list) else value


def _new_id() -> str:
    return secrets.token_hex(4)


def new_line_id() -> str:
    return _new_id()


def load() -> Settings:
    raw: dict = {}
    try:
        if config.SETTINGS_FILE.exists():
            raw = json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raw = {}
    except (OSError, ValueError):
        raw = {}
    return _sanitize(raw)


def save(s: Settings | dict) -> bool:
    data = dict(s)
    data["version"] = config.SETTINGS_VERSION
    try:
        config.HOME_DIR.mkdir(parents=True, exist_ok=True)
        tmp = config.SETTINGS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, config.SETTINGS_FILE)
        return True
    except OSError:
        return False