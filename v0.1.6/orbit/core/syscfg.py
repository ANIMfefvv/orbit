"""系统集成的高级封装：hosts 块、代理例外、git 配置、状态文件、单实例、崩溃恢复。"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time

from . import config, store
from .platform import get_platform
from .platform.base import hidden_proc_kwargs

p = get_platform()


# ────────────────────────────── hosts ──────────────────────────────
def build_hosts_text(original: str, domains: list[str]) -> str:
    """在原始 hosts 基础上：去掉旧块、改写冲突行、追加新块。"""
    wanted = {d.lower() for d in domains}
    out: list[str] = []
    in_block = False
    for raw in original.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if s == config.HOSTS_BEGIN:
            in_block = True
            continue
        if in_block:
            if s == config.HOSTS_END:
                in_block = False
            continue
        if s == config.HOSTS_BLOCK_HEADER:
            continue
        if s.startswith(config.HOSTS_SAVED_PREFIX):
            line = s[len(config.HOSTS_SAVED_PREFIX) :]
            s = line.strip()
        code = s.split("#", 1)[0].strip()
        parts = code.split()
        if len(parts) >= 2 and parts[0] not in ("127.0.0.1", "::1") and any(h.lower() in wanted for h in parts[1:]):
            out.append(config.HOSTS_SAVED_PREFIX + line)
            continue
        out.append(line)
    while out and not out[-1].strip():
        out.pop()
    block = [config.HOSTS_BEGIN, config.HOSTS_BLOCK_HEADER]
    block += [f"127.0.0.1 {d}" for d in domains]
    block.append(config.HOSTS_END)
    return "\n".join(out + [""] + block) + "\n"


def strip_hosts_text(original: str) -> tuple[str, bool]:
    """移除 Orbit 块并恢复被注释的冲突行。返回 (新文本, 是否有改动)。"""
    out: list[str] = []
    in_block = False
    changed = False
    for raw in original.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if s == config.HOSTS_BEGIN:
            in_block = True
            changed = True
            continue
        if in_block:
            if s == config.HOSTS_END:
                in_block = False
            continue
        if s == config.HOSTS_BLOCK_HEADER:
            changed = True
            continue
        if s.startswith(config.HOSTS_SAVED_PREFIX):
            out.append(s[len(config.HOSTS_SAVED_PREFIX) :])
            changed = True
            continue
        out.append(line)
    while out and not out[-1].strip():
        out.pop()
    text = "\n".join(out) + ("\n" if out else "")
    return text, changed


def hosts_block_present() -> bool:
    return config.HOSTS_BEGIN in p.read_hosts()


def apply_hosts(domains: list[str]) -> bool:
    return p.write_hosts(build_hosts_text(p.read_hosts(), domains))


def remove_hosts_block() -> bool:
    text, changed = strip_hosts_text(p.read_hosts())
    if not changed:
        return True
    return p.write_hosts(text)


# ────────────────────────────── 系统代理例外（Windows ProxyOverride） ──────────────────────────────
def override_add(patterns: list[str]) -> dict | None:
    """把域名追加进 ProxyOverride，返回可还原的快照；平台不支持时返回 None。"""
    cur = p.get_override()
    items = [x for x in cur.split(";") if x]
    for pat in patterns:
        if pat and pat not in items:
            items.append(pat)
    if not p.set_override(";".join(items)):
        return None
    return {"before": cur}


def override_restore(snap: dict | None) -> bool:
    if not snap:
        return True
    return p.set_override(str(snap.get("before") or ""))


# ────────────────────────────── git 全局配置 ──────────────────────────────
GIT_PROXY_URLS = ("https://github.com/", "https://codeload.github.com/")


def _git(*args: str) -> tuple[int, str, str]:
    try:
        r = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            timeout=15,
            errors="replace",
            **hidden_proc_kwargs(),
        )
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


def git_available() -> bool:
    return _git("--version")[0] == 0


def _git_get(key: str) -> str | None:
    rc, out, _ = _git("config", "--global", "--get", key)
    return out if rc == 0 and out != "" else None


def _git_set(key: str, value: str | None) -> None:
    if value is None:
        _git("config", "--global", "--unset-all", key)
    else:
        _git("config", "--global", "--replace-all", key, value)


def git_sslverify_get() -> str | None:
    return _git_get("http.sslverify")


def git_sslverify_apply() -> str | None:
    """把 git 全局 http.sslverify 设为 false，返回原值（None 表示原来没设）。"""
    if not git_available():
        return None
    prev = _git_get("http.sslverify")
    if prev is None or str(prev).lower() != "false":
        _git_set("http.sslverify", "false")
    return prev


def git_sslverify_restore(prev: str | None) -> None:
    if not git_available():
        return
    _git_set("http.sslverify", prev)


def git_proxy_apply(proxy_url: str) -> dict | None:
    """给 github/codeload 的 URL 单独设置 git 代理，返回旧值快照。"""
    if not git_available():
        return None
    snap: dict[str, str | None] = {}
    for url in GIT_PROXY_URLS:
        key = f"http.{url}.proxy"
        snap[key] = _git_get(key)
        _git_set(key, proxy_url)
    return snap


def git_proxy_restore(snap: dict | None) -> None:
    if not snap or not git_available():
        return
    for key, prev in snap.items():
        _git_set(key, prev)


def _git_residue_keys() -> list[str]:
    keys: list[str] = []
    for url in GIT_PROXY_URLS:
        keys.append(f"http.{url}.proxy")
        keys.append(f"https.{url}.proxy")
    return keys


def git_residue() -> dict:
    """检查 git 全局配置里是否残留 Orbit 的代理（指向本机代理端口）或 http.sslverify=false。
    返回 {"available": bool, "proxy": [key...], "sslverify": 值或 None}。"""
    out = {"available": False, "proxy": [], "sslverify": None}
    try:
        if not git_available():
            return out
        out["available"] = True
        mark = f"127.0.0.1:{config.PROXY_PORT_BASE}"
        for key in _git_residue_keys():
            v = _git_get(key)
            if v and mark in v:
                out["proxy"].append(key)
        out["sslverify"] = _git_get("http.sslverify")
    except Exception:
        pass
    return out


def git_clean_residue() -> list[str]:
    """清理没有 state.json 可对照时遗留的 git 配置：指向本机代理端口的 git 代理、遗留的 sslverify=false。"""
    acts: list[str] = []
    try:
        if not git_available():
            return acts
        mark = f"127.0.0.1:{config.PROXY_PORT_BASE}"
        for key in _git_residue_keys():
            v = _git_get(key)
            if v and mark in v:
                _git_set(key, None)
                acts.append(f"清除 git 遗留代理 {key}")
        if str(_git_get("http.sslverify") or "").lower() == "false":
            _git_set("http.sslverify", None)
            acts.append("恢复 git http.sslverify（移除遗留的 false）")
    except Exception:
        pass
    return acts


# ────────────────────────────── 崩溃恢复状态文件 ──────────────────────────────
def save_state(payload: dict) -> None:
    data = dict(payload)
    data["pid"] = os.getpid()
    data["at"] = time.time()
    store.write_json(config.STATE_FILE, data)


def load_state() -> dict | None:
    st = store.read_json(config.STATE_FILE, None)
    return st if isinstance(st, dict) else None


def clear_state() -> None:
    try:
        config.STATE_FILE.unlink()
    except OSError:
        pass


def pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    if sys.platform.startswith("win"):
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.OpenProcess(0x1000, 0, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
            return bool(ok) and code.value == 259
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def recover_from_state() -> list[str]:
    """启动时对账：如果上次异常退出，把残留的 hosts / 代理 / DNS / git 全部还原。"""
    st = load_state()
    if not st:
        return []
    pid = int(st.get("pid") or 0)
    if pid and pid != os.getpid() and pid_alive(pid):
        return []  # 另一个实例还在运行，别去动它
    actions: list[str] = []
    try:
        if st.get("pac"):
            try:
                if p.proxy_restore(st["pac"]):
                    actions.append("恢复系统代理")
            except Exception:
                pass
        if st.get("dns"):
            try:
                if p.dns_restore(st["dns"]):
                    actions.append("恢复网卡 DNS")
            except Exception:
                pass
        if isinstance(st.get("override"), dict):
            try:
                if override_restore(st["override"]):
                    actions.append("恢复代理例外列表")
            except Exception:
                pass
        if st.get("sslverify_changed"):
            try:
                git_sslverify_restore(st.get("sslverify"))
                actions.append("恢复 git http.sslverify")
            except Exception:
                pass
        if st.get("git_proxy"):
            try:
                git_proxy_restore(st["git_proxy"])
                actions.append("恢复 git 代理配置")
            except Exception:
                pass
        if hosts_block_present():
            if remove_hosts_block():
                actions.append("移除 hosts 中的 Orbit 域名块")
    finally:
        clear_state()
    return actions


# ────────────────────────────── 单实例 ──────────────────────────────
_MUTEX = None
_LOCK_FH = None


def acquire_single_instance() -> bool:
    global _MUTEX, _LOCK_FH
    if sys.platform.startswith("win"):
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.CreateMutexW(None, 0, "Local\\OrbitSingleInstance")
        if not handle:
            return True
        if k32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            k32.CloseHandle(ctypes.c_void_p(handle))
            return False
        _MUTEX = handle
        return True
    try:
        import fcntl

        config.HOME_DIR.mkdir(parents=True, exist_ok=True)
        fh = open(config.HOME_DIR / "orbit.lock", "a+")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        _LOCK_FH = fh
        return True
    except Exception:
        return True


# ────────────────────────────── 开机自启 ──────────────────────────────
def autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --hidden'
    entry = config.app_dir() / "run.py"
    return f'"{sys.executable}" "{entry}" --hidden'


def set_autostart(enabled: bool) -> bool:
    return p.set_autostart(bool(enabled), autostart_command())


def autostart_enabled() -> bool:
    return p.autostart_enabled()