"""系统托盘：左键打开主界面，右键菜单（加速/停止、桌宠、退出）。"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import icons, theme
from .pet import QUICK_TOOLS


class OrbitTray(QObject):
    open_requested = Signal()
    toggle_requested = Signal()
    pet_toggle_requested = Signal()
    quit_requested = Signal()
    tool_requested = Signal(str)  # 右键菜单 → 小工具

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "stopped"
        self._mode_label = ""
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self.icon = QSystemTrayIcon(parent)
        self.icon.setIcon(icons.logo_icon(64))
        self.icon.setToolTip("Orbit 轨道")
        col = theme.colors()["text2"]
        self.menu = QMenu()
        theme.style_menu(self.menu)
        self.act_open = QAction(icons.icon("home", col, 16), "打开 Orbit", self.menu)
        self.act_open.triggered.connect(self.open_requested.emit)
        self.act_toggle = QAction(icons.icon("power", col, 16), "开始加速", self.menu)
        self.act_toggle.triggered.connect(self.toggle_requested.emit)
        # 小工具子菜单
        self.tool_menu = QMenu("小工具", self.menu)
        theme.style_menu(self.tool_menu)
        self.tool_menu.setIcon(icons.icon("timer", col, 16))
        for key, label, icon_name in QUICK_TOOLS:
            act = QAction(icons.icon(icon_name, col, 16), label, self.tool_menu)
            act.triggered.connect(lambda _checked=False, k=key: self.tool_requested.emit(k))
            self.tool_menu.addAction(act)
        self.act_pet = QAction(icons.icon("pet", col, 16), "显示 / 隐藏桌宠", self.menu)
        self.act_pet.triggered.connect(self.pet_toggle_requested.emit)
        self.act_quit = QAction(icons.icon("close", col, 16), "退出 Orbit", self.menu)
        self.act_quit.triggered.connect(self.quit_requested.emit)
        self.menu.addAction(self.act_open)
        self.menu.addAction(self.act_toggle)
        self.menu.addMenu(self.tool_menu)
        self.menu.addSeparator()
        self.menu.addAction(self.act_pet)
        self.menu.addSeparator()
        self.menu.addAction(self.act_quit)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)

    def _activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.open_requested.emit()

    def start(self) -> None:
        if self.available:
            self.icon.show()

    def stop(self) -> None:
        try:
            self.icon.hide()
        except Exception:
            pass

    def update_state(self, snap: dict) -> None:
        state = snap.get("state", "stopped")
        mode_label = snap.get("mode_label") or ""
        self._state = state
        self._mode_label = mode_label
        text = {
            "running": f"加速中 · {mode_label}" if mode_label else "加速中",
            "starting": "正在启动…",
            "stopping": "正在停止…",
            "error": "启动失败",
            "stopped": "未加速",
        }.get(state, "未加速")
        self.icon.setToolTip(f"Orbit 轨道 — {text}")
        if state in ("running", "starting", "stopping"):
            self.act_toggle.setText("停止加速")
        else:
            self.act_toggle.setText("开始加速")

    def notify(self, title: str, text: str, ms: int = 3500) -> bool:
        if not self.available or not self.icon.isVisible():
            return False
        try:
            self.icon.showMessage(title, text, icons.logo_icon(48), ms)
            return True
        except Exception:
            return False