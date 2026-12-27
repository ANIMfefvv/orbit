"""平台适配层入口：按运行系统返回对应实现（单例）。"""
from __future__ import annotations

import sys

from .base import Platform

_INSTANCE: Platform | None = None


def get_platform() -> Platform:
    global _INSTANCE
    if _INSTANCE is not None:
        return _INSTANCE
    if sys.platform.startswith("win"):
        from .win import WinPlatform

        _INSTANCE = WinPlatform()
    elif sys.platform == "darwin":
        from .macos import MacPlatform

        _INSTANCE = MacPlatform()
    else:
        from .linux import LinuxPlatform

        _INSTANCE = LinuxPlatform()
    return _INSTANCE


__all__ = ["Platform", "get_platform"]