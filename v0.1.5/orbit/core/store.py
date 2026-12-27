"""data/usage.json 等 JSON 持久化小工具：原子写入、用量统计、已见域名。"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from . import config


def read_json(path: Path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return default


def write_json(path: Path, data) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


class Usage:
    """累计用量：请求数、上下行字节、加速秒数。"""

    def __init__(self):
        self._lock = threading.Lock()
        raw = read_json(config.USAGE_FILE, {})
        self.requests = int(raw.get("requests") or 0)
        self.bytes_up = int(raw.get("bytes_up") or 0)
        self.bytes_down = int(raw.get("bytes_down") or 0)
        self.seconds = float(raw.get("seconds") or 0.0)
        self.since = float(raw.get("since") or time.time())
        self.updated = float(raw.get("updated") or 0.0)
        self._dirty = False
        self._last_save = 0.0

    def add(self, requests: int = 0, up: int = 0, down: int = 0, seconds: float = 0.0) -> None:
        with self._lock:
            self.requests += int(requests)
            self.bytes_up += int(up)
            self.bytes_down += int(down)
            self.seconds += float(seconds)
            self.updated = time.time()
            self._dirty = True

    def save(self, force: bool = False) -> None:
        now = time.time()
        with self._lock:
            if not self._dirty:
                return
            if not force and now - self._last_save < 5.0:
                return
            data = {
                "version": 1,
                "requests": self.requests,
                "bytes_up": self.bytes_up,
                "bytes_down": self.bytes_down,
                "seconds": round(self.seconds, 1),
                "since": self.since,
                "updated": self.updated,
            }
            self._last_save = now
            self._dirty = False
        write_json(config.USAGE_FILE, data)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "requests": self.requests,
                "bytes_up": self.bytes_up,
                "bytes_down": self.bytes_down,
                "seconds": self.seconds,
                "since": self.since,
                "updated": self.updated,
            }


class Endpoints:
    """曾经测速/解析过的域名列表（endpoints.json）。"""

    def __init__(self):
        self._lock = threading.Lock()
        raw = read_json(config.ENDPOINTS_FILE, {})
        hosts = raw.get("hosts") if isinstance(raw, dict) else []
        self.hosts: list[str] = [str(h) for h in (hosts or []) if str(h)]
        self._dirty = False

    def add(self, host: str) -> None:
        h = (host or "").strip().lower()
        if not h:
            return
        with self._lock:
            if h not in self.hosts:
                self.hosts.append(h)
                self._dirty = True

    def save(self, force: bool = False) -> None:
        with self._lock:
            if not self._dirty and not force:
                return
            data = {"version": 1, "hosts": list(self.hosts)}
            self._dirty = False
        write_json(config.ENDPOINTS_FILE, data)