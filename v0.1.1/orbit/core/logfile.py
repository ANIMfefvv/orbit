"""Orbit 日志：写入 orbit-data/orbit.log（按大小轮转），并保留内存最近记录供界面查看。"""
from __future__ import annotations

import os
import threading
from collections import deque
from datetime import datetime

from . import config

_LOCK = threading.Lock()
_LISTENERS: list = []
_RECENT: deque[str] = deque(maxlen=400)
_LEVELS = {"debug": 10, "info": 20, "warn": 30, "warning": 30, "error": 40}
_MIN_LEVEL = 20


def set_level(name: str) -> None:
    global _MIN_LEVEL
    _MIN_LEVEL = _LEVELS.get(str(name).lower(), 20)


def _rotate_if_needed() -> None:
    try:
        path = config.LOG_FILE
        if path.exists() and path.stat().st_size > config.LOG_MAX_BYTES:
            old = path.with_suffix(path.suffix + ".1")
            if old.exists():
                old.unlink()
            os.replace(path, old)
    except OSError:
        pass


def write(message: str, level: str = "Info", category: str = "Orbit") -> None:
    """写一行日志。签名故意保持 (message, level=, category=)，方便各模块直接调用。"""
    lv = str(level or "Info").capitalize()
    if _LEVELS.get(lv.lower(), 20) < _MIN_LEVEL:
        return
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    line = f"{stamp}|{lv}|{category}|{message}"
    with _LOCK:
        _RECENT.append(line)
        try:
            config.HOME_DIR.mkdir(parents=True, exist_ok=True)
            _rotate_if_needed()
            with open(config.LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
        listeners = list(_LISTENERS)
    for cb in listeners:
        try:
            cb(line)
        except Exception:
            pass


def debug(message: str, category: str = "Orbit") -> None:
    write(message, "Debug", category)


def info(message: str, category: str = "Orbit") -> None:
    write(message, "Info", category)


def warn(message: str, category: str = "Orbit") -> None:
    write(message, "Warn", category)


def error(message: str, category: str = "Orbit") -> None:
    write(message, "Error", category)


def exception(message: str, category: str = "Orbit") -> None:
    import traceback

    write(message + "\n" + traceback.format_exc(), "Error", category)


def recent(n: int = 200) -> list[str]:
    with _LOCK:
        items = list(_RECENT)
    return items[-n:]


def add_listener(cb) -> None:
    with _LOCK:
        if cb not in _LISTENERS:
            _LISTENERS.append(cb)


def remove_listener(cb) -> None:
    with _LOCK:
        if cb in _LISTENERS:
            _LISTENERS.remove(cb)


def clear_recent() -> None:
    with _LOCK:
        _RECENT.clear()