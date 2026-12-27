"""Orbit 轨道 · 应用入口：装配 引擎 / 本机 API / 成就 / 主题 / 主窗口 / 托盘 / 桌宠。"""
from __future__ import annotations

import sys

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from .core import config, settings as settings_mod, syscfg
from .core.achievements import AchievementManager
from .core.apiserver import ApiServer
from .core.engine import Engine
from .core.logfile import info as _log_info
from .core.logfile import warn as _log_warn
from .ui import icons, theme
from .ui.main_window import MainWindow
from .ui.tray import OrbitTray


class _UnlockBridge(QObject):
    unlocked = Signal(object)


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ANIM.Orbit")
    except Exception:
        pass


def _run_doctor_cli(quick: bool = False, fix: bool = False) -> int:
    """Orbit.exe --doctor：不开界面，跑一遍体检并把报告写到 orbit-data/diagnose/ 后打开。"""
    import datetime as dt

    from .core import doctor

    rep = doctor.run_checks(online=not quick, fix=fix)
    text = rep.text()
    try:
        if sys.stdout is not None:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            print(text)
    except Exception:
        pass
    try:
        out_dir = config.HOME_DIR / "diagnose"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = out_dir / f"report-{stamp}.txt"
        path.write_text(text, encoding="utf-8-sig")
        _log_info(f"体检报告已写入 {path}", "Doctor")
        if sys.platform.startswith("win"):
            import os

            os.startfile(str(path))  # noqa: S606
    except Exception:
        pass
    return 0 if rep.overall() != "fail" else 1


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--doctor" in args:
        return _run_doctor_cli(quick="--quick" in args, fix="--fix" in args)
    hidden = "--hidden" in args
    _set_windows_app_id()

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Orbit")
    app.setApplicationDisplayName(config.APP_TITLE)
    app.setOrganizationName("ANIM")
    app.setApplicationVersion(config.VERSION)
    app.setWindowIcon(icons.logo_icon(64))
    app.setQuitOnLastWindowClosed(False)
    try:
        app.setStyle("Fusion")
    except Exception:
        pass

    # ── 单实例 ──
    if not syscfg.acquire_single_instance():
        if not hidden:
            QMessageBox.information(None, config.APP_TITLE, "Orbit 已在运行中。\n请查看系统托盘里的 Orbit 图标。")
        return 0

    # ── 上次异常退出遗留的系统设置回收 ──
    try:
        actions = syscfg.recover_from_state()
        if actions:
            _log_info(f"已回收上次异常退出的系统更改：{', '.join(actions)}", "App")
    except Exception as exc:  # noqa: BLE001
        _log_warn(f"回收系统状态失败：{exc}", "App")

    settings = settings_mod.load()
    theme.apply_theme(app, str(settings.get("theme") or "system"))

    # ── 内核 ──
    engine = Engine(settings)
    api = ApiServer(engine)
    engine.api = api
    engine.ensure_thread()

    # ── 成就 ──
    mgr = AchievementManager()
    mgr.on_unlock = lambda ach: None  # 稍后换成信号桥（需要先有窗口引用）

    # ── 托盘 ──
    tray = OrbitTray(app)

    window = MainWindow(app, engine, mgr, settings, tray)

    # 成就解锁 → 通知 + 桌宠台词
    bridge = _UnlockBridge(app)
    window._unlock_bridge = bridge  # 防止被 GC

    def _on_unlocked(ach) -> None:
        name = getattr(ach, "name", str(ach))
        desc = getattr(ach, "desc", "")
        hidden_ach = bool(getattr(ach, "hidden", False))
        if hidden_ach:
            window.notify(f"发现隐藏成就 · {name}", desc)
        else:
            window.notify(f"成就解锁 · {name}", desc)
        if window.pet is not None and settings.get("pet_enabled", True):
            try:
                line = f"发现隐藏徽章「{name}」！" if hidden_ach else f"解锁新徽章「{name}」！"
                window.pet.say(line, 4.0)
            except RuntimeError:
                pass

    bridge.unlocked.connect(_on_unlocked)
    mgr.on_unlock = lambda ach: bridge.unlocked.emit(ach)

    # 本机 API 的扩展数据源
    def _pet_state() -> dict:
        pet = window.pet
        return {
            "enabled": bool(settings.get("pet_enabled", True)),
            "size": str(settings.get("pet_size") or "m"),
            "state": getattr(pet, "state", "stopped") if pet is not None else "stopped",
            "mood": getattr(pet, "mood", "normal") if pet is not None else "normal",
            "visible": bool(pet.isVisible()) if pet is not None else False,
        }

    engine.extra_providers = {"achievements": mgr.state, "pet": _pet_state}

    # 本机 API 服务
    if settings.get("api_enabled", True):
        window.run_bg(lambda: engine._submit(api.start(), 10.0))

    # ── 托盘联动 ──
    tray.open_requested.connect(window.show_main)
    tray.toggle_requested.connect(window.toggle_accel)
    tray.tool_requested.connect(window.open_tool)
    tray.quit_requested.connect(window.quit_app)

    def _toggle_pet_from_tray() -> None:
        settings["pet_enabled"] = not bool(settings.get("pet_enabled", True))
        window.save_settings()
        window.apply_pet_settings()
        try:
            window.settings_page.sw_pet.set_checked(bool(settings["pet_enabled"]))
        except Exception:
            pass

    tray.pet_toggle_requested.connect(_toggle_pet_from_tray)
    tray.start()

    # ── 桌宠 ──
    window.apply_pet_settings()

    # ── 成就状态定期落盘（save 内部有 3 秒节流）──
    from PySide6.QtCore import QTimer

    _save_timer = QTimer(app)
    _save_timer.setInterval(4000)
    _save_timer.timeout.connect(mgr.save)
    _save_timer.start()
    app.aboutToQuit.connect(lambda: mgr.save(force=True))
    window._save_timer = _save_timer

    # ── 显示主界面（--hidden 时只驻留托盘+桌宠）──
    if not hidden:
        window.show_main()
    else:
        window.request_snapshot()

    return int(app.exec())