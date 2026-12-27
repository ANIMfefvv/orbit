"""主窗口：无边框圆角、macOS 系统设置风格侧栏 + 5 个页面 + 托盘 + 桌宠联动。"""
from __future__ import annotations

import datetime as _dt
import json
import threading
import time

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import config, settings as settings_mod
from . import icons, theme
from .pages.achievements import AchievementsPage
from .pages.dashboard import DashboardPage
from .pages.lines import LinesPage
from .pages.settings import SettingsPage
from .pages.tools import ToolsPage
from .pet import PetWindow

NAV = [
    ("首页", "home"),
    ("线路", "route"),
    ("成就", "trophy"),
    ("小工具", "timer"),
    ("设置", "gear"),
]

DEFAULT_SIZE = (1020, 700)
MIN_SIZE = (930, 620)


class TrafficButton(QAbstractButton):
    """macOS 交通灯按钮（红=关闭 / 黄=最小化 / 绿=最大化）。"""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(14, 14)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False
        self.setToolTip({"close": "关闭", "min": "最小化", "max": "最大化"}[kind])

    def enterEvent(self, ev):
        self._hover = True
        self.update()

    def leaveEvent(self, ev):
        self._hover = False
        self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        col = {"close": "#FF5F57", "min": "#FEBC2E", "max": "#28C840"}[self.kind]
        p.setPen(QPen(QColor(0, 0, 0, 28), 1))
        p.setBrush(QColor(col))
        p.drawEllipse(1, 1, 12, 12)
        if self._hover:
            pen = QPen(QColor(70, 40, 0, 190) if self.kind != "close" else QColor(90, 0, 0, 190), 1.5)
            p.setPen(pen)
            cx, cy = 7.0, 7.0
            if self.kind == "close":
                p.drawLine(4, 4, 10, 10)
                p.drawLine(10, 4, 4, 10)
            elif self.kind == "min":
                p.drawLine(4, 7, 10, 7)
            else:
                p.drawLine(4, 7, 10, 7)
                p.drawLine(7, 4, 7, 10)
        p.end()


class TitleBar(QWidget):
    """内容区顶部的拖拽条（双击最大化/还原）。"""

    def __init__(self, window: "MainWindow"):
        super().__init__(window.root)
        self.setObjectName("titlebar")
        self._w = window
        self.setFixedHeight(34)
        self._press_global: QPoint | None = None
        self._press_win: QPoint | None = None

    def mousePressEvent(self, ev) -> None:
        if ev.button() != Qt.LeftButton:
            return
        win = self._w
        handle = win.windowHandle()
        if handle is not None and not win.is_maximized():
            try:
                if handle.startSystemMove():
                    return
            except Exception:
                pass
        self._press_global = ev.globalPosition().toPoint()
        self._press_win = QPoint(win.x(), win.y())

    def mouseMoveEvent(self, ev) -> None:
        if self._press_global is None or self._press_win is None:
            return
        win = self._w
        if win.is_maximized():
            return
        delta = ev.globalPosition().toPoint() - self._press_global
        win.move(self._press_win + delta)

    def mouseReleaseEvent(self, ev) -> None:
        self._press_global = None
        self._press_win = None

    def mouseDoubleClickEvent(self, ev) -> None:
        self._w.toggle_maximize()


class MainWindow(QWidget):
    evt_received = Signal(dict)
    bg_done = Signal(object)

    def __init__(self, app: QApplication, engine, mgr, settings, tray, parent=None):
        super().__init__(parent)
        self.app = app
        self.engine = engine
        self.mgr = mgr  # AchievementManager
        self.settings = settings
        self.tray = tray
        self.pet: PetWindow | None = None
        self.root: QWidget | None = None
        self.pages: list[QWidget] = []
        self.nav_buttons: list[QPushButton] = []
        self._page_idx = 0
        self._snap: dict = {}
        self._last_state = "stopped"
        self._closing = False
        self._quitting = False
        self._hidden_hint_shown = False
        self._no_usable_notified = False
        self._fast_line_bumped = False
        self._bg_tasks = 0
        self._outer: QVBoxLayout | None = None
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)
        self._toast: QLabel | None = None

        self.setWindowTitle(f"{config.APP_TITLE} v{config.VERSION}")
        self.setWindowIcon(icons.logo_icon(64))
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMinimumSize(MIN_SIZE[0], MIN_SIZE[1])

        self.evt_received.connect(self._on_engine_event)
        self.bg_done.connect(self._on_bg_done)
        self.engine.add_listener(self._engine_event_cb)

        self._build_ui()
        self._restore_geometry()

        # 每秒刷新一次快照 + 页面
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._tick)
        self._tick_timer.start()
        # 200ms 快节拍：小工具计时 + 首页按钮动画（仅在可见时绘制）
        self._fast_timer = QTimer(self)
        self._fast_timer.setInterval(200)
        self._fast_timer.timeout.connect(self._fast_tick)
        self._fast_timer.start()
        # 跟随系统深浅色
        self._sys_theme_timer = QTimer(self)
        self._sys_theme_timer.setInterval(3000)
        self._sys_theme_timer.timeout.connect(self._watch_system_theme)
        self._sys_theme_timer.start()
        self._last_sys_dark = theme.system_is_dark()

        QTimer.singleShot(0, self._tick)

    # ══════════════════ 界面构建 ══════════════════
    def _build_ui(self) -> None:
        if self._outer is None:
            self._outer = QVBoxLayout(self)
            self._outer.setContentsMargins(0, 0, 0, 0)
            self._outer.setSpacing(0)
        outer = self._outer
        while outer.count():
            item = outer.takeAt(0)
            w = item.widget()
            if w is not None and w is not self.root:
                w.setParent(None)
        self.root = QWidget(self)
        self.root.setObjectName("root")
        outer.addWidget(self.root)

        root_lay = QHBoxLayout(self.root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # ── 侧栏 ──
        sidebar = QWidget(self.root)
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(206)
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(14, 14, 12, 14)
        sl.setSpacing(4)

        lights = QHBoxLayout()
        lights.setContentsMargins(2, 0, 0, 0)
        lights.setSpacing(8)
        self.btn_close = TrafficButton("close")
        self.btn_min = TrafficButton("min")
        self.btn_max = TrafficButton("max")
        self.btn_close.clicked.connect(self.close)
        self.btn_min.clicked.connect(self.showMinimized)
        self.btn_max.clicked.connect(self.toggle_maximize)
        for b in (self.btn_close, self.btn_min, self.btn_max):
            lights.addWidget(b)
        lights.addStretch(1)
        sl.addLayout(lights)
        sl.addSpacing(12)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(4, 0, 0, 0)
        title_row.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(icons.logo_pixmap(26))
        logo.setStyleSheet("background: transparent;")
        title_row.addWidget(logo)
        app_title = QLabel("ORBIT · 轨道")
        app_title.setProperty("class", "appTitle")
        title_row.addWidget(app_title)
        title_row.addStretch(1)
        sl.addLayout(title_row)
        sl.addSpacing(10)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for i, (name, icon_name) in enumerate(NAV):
            b = QPushButton(name)
            b.setProperty("class", "navItem")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setIcon(icons.icon(icon_name, theme.colors()["text2"], 18))
            b.setIconSize(QSize(17, 17))
            b.clicked.connect(lambda _=False, idx=i: self.set_page(idx))
            self.nav_group.addButton(b, i)
            self.nav_buttons.append(b)
            sl.addWidget(b)
        sl.addStretch(1)

        # 底部状态
        self.side_dot = QLabel("●")
        self.side_state = QLabel("未加速")
        self.side_state.setProperty("class", "sideState")
        self.side_mode = QLabel("自动选择")
        self.side_mode.setProperty("class", "sideVersion")
        state_box = QFrame()
        state_box.setProperty("class", "cardAlt")
        state_box.setAttribute(Qt.WA_StyledBackground, True)
        sb = QHBoxLayout(state_box)
        sb.setContentsMargins(10, 8, 10, 8)
        sb.setSpacing(8)
        self.side_dot.setStyleSheet(f"color: {theme.colors()['text3']}; font-size: 11px; background: transparent;")
        sb.addWidget(self.side_dot, 0, Qt.AlignTop)
        scol = QVBoxLayout()
        scol.setSpacing(1)
        scol.addWidget(self.side_state)
        scol.addWidget(self.side_mode)
        sb.addLayout(scol, 1)
        sl.addWidget(state_box)
        ver = QLabel(f"Orbit v{config.VERSION} · GPL-3.0")
        ver.setProperty("class", "sideVersion")
        ver.setAlignment(Qt.AlignCenter)
        sl.addWidget(ver)

        root_lay.addWidget(sidebar)

        # ── 内容区 ──
        content = QWidget(self.root)
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.titlebar = TitleBar(self)
        cl.addWidget(self.titlebar)

        self.stack = QStackedWidget()
        cl.addWidget(self.stack, 1)
        root_lay.addWidget(content, 1)

        # 页面
        self.dashboard = DashboardPage(self.engine, self)
        self.lines_page = LinesPage(self.engine, self)
        self.achievements_page = AchievementsPage(self.engine, self, self.mgr)
        self.tools_page = ToolsPage(self.engine, self, self.mgr)
        self.settings_page = SettingsPage(self.engine, self)
        self.pages = [self.dashboard, self.lines_page, self.achievements_page, self.tools_page, self.settings_page]
        for pg in self.pages:
            self.stack.addWidget(pg)

        # 全局防横向溢出：所有滚动区域都不显示横向滚动条（内容过长时用省略号 / 换行处理）
        try:
            for sa in self.root.findChildren(QScrollArea):
                sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        except Exception:
            pass

        # 尺寸手柄（无边框窗口缩放）
        self.grip = QSizeGrip(self.root)
        self.grip.setFixedSize(16, 16)
        self.grip.setStyleSheet("background: transparent;")
        self.grip.raise_()

        # Toast 浮层
        self._toast = QLabel(self.root)
        self._toast.setWordWrap(False)
        self._toast.setAlignment(Qt.AlignCenter)
        self._toast.setVisible(False)
        self._toast.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        self.set_page(self._page_idx, from_nav=False)

    def _destroy_ui(self) -> None:
        for pg in self.pages:
            pg.setParent(None)
            pg.deleteLater()
        self.pages = []
        self.nav_buttons = []
        if self.root is not None:
            self.root.setParent(None)
            self.root.deleteLater()
            self.root = None

    def _rebuild_ui(self) -> None:
        idx = self._page_idx
        self._destroy_ui()
        self._build_ui()
        self.set_page(idx, from_nav=False)
        self._place_grip()
        self._place_toast()
        self._tick()
        self.update()

    # ══════════════════ 窗口行为 ══════════════════
    def is_maximized(self) -> bool:
        return bool(self.windowState() & Qt.WindowMaximized) or bool(getattr(self, "_fake_max", False))

    def toggle_maximize(self) -> None:
        if getattr(self, "_fake_max", False):
            self._fake_max = False
            r = getattr(self, "_pre_max_rect", None)
            if r is not None:
                self.setGeometry(r)
            self._set_maximized_style(False)
            return
        if self.windowState() & Qt.WindowMaximized:
            self.showNormal()
            self._set_maximized_style(False)
            return
        self._pre_max_rect = self.geometry()
        scr = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self._fake_max = True
            self.setGeometry(g)
            self._set_maximized_style(True)

    def _set_maximized_style(self, on: bool) -> None:
        if self.root is None:
            return
        self.root.setProperty("maximized", "true" if on else "false")
        theme.repolish(self.root)

    def changeEvent(self, ev) -> None:
        if ev.type() == QEvent.WindowStateChange and self.root is not None:
            on = bool(self.windowState() & Qt.WindowMaximized)
            self._set_maximized_style(on)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._place_grip()
        self._place_toast()

    def _place_grip(self) -> None:
        if self.root is not None and getattr(self, "grip", None) is not None:
            self.grip.move(self.root.width() - 18, self.root.height() - 18)
            self.grip.raise_()

    def _restore_geometry(self) -> None:
        geo = str(self.settings.get("window_geometry") or "").strip()
        w, h = DEFAULT_SIZE
        x = y = None
        if geo:
            try:
                parts = [int(float(p)) for p in geo.split(",")]
                if len(parts) >= 2:
                    x, y = parts[0], parts[1]
                if len(parts) >= 4:
                    w, h = parts[2], parts[3]
            except ValueError:
                pass
        w = max(MIN_SIZE[0], min(w, 2400))
        h = max(MIN_SIZE[1], min(h, 1600))
        self.resize(w, h)
        if x is not None and y is not None:
            target = QRect(x, y, w, h)
            ok = False
            for scr in QApplication.screens():
                if scr.availableGeometry().intersected(target).width() >= 200 and scr.availableGeometry().intersected(target).height() >= 120:
                    ok = True
                    break
            if ok:
                self.move(x, y)
                return
        scr = QApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self.move(g.center().x() - w // 2, g.center().y() - h // 2 - 20)

    def _save_geometry(self) -> None:
        try:
            if getattr(self, "_fake_max", False) and getattr(self, "_pre_max_rect", None) is not None:
                r = self._pre_max_rect
            elif self.isMaximized() and getattr(self, "_pre_max_rect", None) is not None:
                r = self._pre_max_rect
            else:
                r = self.geometry()
            self.settings["window_geometry"] = f"{r.x()},{r.y()},{r.width()},{r.height()}"
        except Exception:
            pass

    # ══════════════════ 页面切换 ══════════════════
    def set_page(self, idx: int, from_nav: bool = True) -> None:
        idx = max(0, min(len(self.pages) - 1, int(idx)))
        self._page_idx = idx
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.nav_buttons):
            b.blockSignals(True)
            b.setChecked(i == idx)
            b.blockSignals(False)
        # 切换页面时重新上色图标（选中态用强调色）
        self._refresh_nav_colors()
        if from_nav and self._snap:
            self._tick_page(idx)

    def _refresh_nav_colors(self) -> None:
        c = theme.colors()
        for i, b in enumerate(self.nav_buttons):
            name = NAV[i][1]
            b.setIcon(icons.icon(name, c["accent"] if i == self._page_idx else c["text2"], 18))

    # ══════════════════ 主题 ══════════════════
    def apply_theme_pref(self, pref: str) -> None:
        theme.apply_theme(self.app, pref)
        self._last_sys_dark = theme.system_is_dark()
        QTimer.singleShot(0, self._rebuild_ui)

    def _watch_system_theme(self) -> None:
        if str(self.settings.get("theme") or "system") != "system":
            return
        dark = theme.system_is_dark()
        if dark != self._last_sys_dark:
            self._last_sys_dark = dark
            theme.apply_theme(self.app, "system")
            self._rebuild_ui()

    # ══════════════════ 快照与定时刷新 ══════════════════
    def _tick(self) -> None:
        if self._closing or self.root is None:
            return
        try:
            snap = self.engine.snapshot()
        except Exception:
            return
        self._apply_snap(snap)

    def request_snapshot(self) -> None:
        QTimer.singleShot(0, self._tick)

    def _apply_snap(self, snap: dict) -> None:
        self._snap = snap
        prev_state = self._last_state
        state = snap.get("state", "stopped")
        self._last_state = state
        mode_label = snap.get("mode_label") or ""
        c = theme.colors()

        # 侧栏状态
        dot_col = {"running": c["success"], "starting": c["warn"], "stopping": c["warn"], "error": c["danger"]}.get(state, c["text3"])
        if self.side_dot is not None:
            try:
                self.side_dot.setStyleSheet(f"color: {dot_col}; font-size: 11px; background: transparent;")
                self.side_state.setText({"running": "加速中", "starting": "正在启动…", "stopping": "正在停止…", "error": "启动失败", "stopped": "未加速"}.get(state, "未加速"))
                self.side_mode.setText(mode_label or "自动选择")
            except RuntimeError:
                pass

        # 状态跃迁：启动失败 / 成功提示
        if prev_state != state:
            if state == "error":
                err = snap.get("error") or "未知错误"
                self.notify("启动失败", err[:90])
            elif state == "running" and prev_state in ("starting",):
                self.mgr.bump("starts", 1)
                h = _dt.datetime.now().hour
                if 0 <= h < 5:
                    self.mgr.bump("night_owl", 1)
                elif 5 <= h < 7:
                    self.mgr.bump("early_bird", 1)
                if self.pet is not None:
                    self.pet.say("轨道已就位，出发！", 3.0)

        # 隐藏成就：用达标线路加速 / 无达标线路提示
        if state == "running" and snap.get("active_line_id"):
            if not self._fast_line_bumped:
                self._fast_line_bumped = True
                try:
                    self.mgr.bump("fast_line", 1)
                except Exception:
                    pass
        elif state != "running":
            self._fast_line_bumped = False

        has_lines = bool(snap.get("lines")) and bool(snap.get("lines_last_refresh"))
        usable_n = int(snap.get("lines_usable") or 0)
        if state == "running" and has_lines and usable_n == 0:
            if not self._no_usable_notified:
                self._no_usable_notified = True
                limit = int(snap.get("max_latency_ms", 150) or 150)
                self.notify("暂无达标线路", f"当前没有 ≤{limit} ms 的线路，正在自动加快重测；可在设置里调整延迟上限")
        elif usable_n > 0 or state != "running":
            self._no_usable_notified = False

        # 托盘 & 桌宠
        try:
            self.tray.update_state(snap)
        except Exception:
            pass
        if self.pet is not None and self.settings.get("pet_enabled", True):
            try:
                self.pet.set_state(state if state in ("running", "starting", "stopping", "error") else "stopped", mode_label)
            except RuntimeError:
                pass

        # 成就指标（用量类，直接同步最大值）
        try:
            u = snap.get("usage") or {}
            self.mgr.set_max("requests", float(u.get("requests", 0) or 0))
            self.mgr.set_bytes_total(float(u.get("bytes_up", 0) or 0) + float(u.get("bytes_down", 0) or 0))
            self.mgr.set_max("seconds", float(u.get("seconds", 0) or 0))
            self.mgr.set_max("custom_lines", sum(1 for l in (snap.get("lines") or []) if not l.get("auto")))
        except Exception:
            pass

        if self.isVisible() and self.root is not None:
            self._tick_page(self._page_idx)

    def _tick_page(self, idx: int) -> None:
        snap = self._snap
        if not snap or idx >= len(self.pages):
            return
        page = self.pages[idx]
        try:
            if idx == 0:
                page.tick(snap)
            elif idx == 1:
                page.tick(snap)
            elif idx == 2:
                page.tick(snap)
            elif idx == 4:
                page.tick(snap)
        except Exception as exc:  # 防止单个页面异常拖垮整个刷新
            print(f"[orbit] page {idx} tick error: {exc}")

    def _fast_tick(self) -> None:
        if self._closing or self.root is None:
            return
        # 小工具计时（与页面是否可见无关，番茄钟/闹钟在后台也要走）
        try:
            self.tools_page.tick()
        except Exception:
            pass
        if self.isVisible() and self._page_idx == 0:
            try:
                self.dashboard.power.tick()
            except Exception:
                pass

    # ══════════════════ 引擎事件（线程安全转发） ══════════════════
    def _engine_event_cb(self, event: dict) -> None:
        try:
            self.evt_received.emit(dict(event))
        except Exception:
            pass

    def _on_engine_event(self, event: dict) -> None:
        if self._closing:
            return
        t = event.get("type")
        if t in ("state", "lines"):
            QTimer.singleShot(30, self._tick)

    # ══════════════════ 后台任务 ══════════════════
    def run_bg(self, fn, after=None) -> None:
        """在后台线程执行 fn()，完成后在 UI 线程调用 after(result)。"""
        self._bg_tasks += 1

        def work():
            try:
                res = fn()
            except Exception as exc:  # noqa: BLE001
                res = exc
            try:
                self.bg_done.emit((after, res))
            except Exception:
                pass

        threading.Thread(target=work, name="orbit-bg", daemon=True).start()

    def _on_bg_done(self, payload) -> None:
        self._bg_tasks = max(0, self._bg_tasks - 1)
        if self._closing:
            return
        after, res = payload
        if callable(after):
            try:
                after(res)
            except Exception as exc:
                print(f"[orbit] after callback error: {exc}")
        self.request_snapshot()

    # ══════════════════ 业务动作 ══════════════════
    def toggle_accel(self) -> None:
        state = self.engine.state
        if state in ("running", "starting", "stopping"):
            self.run_bg(lambda: self.engine.stop(), after=self._after_stop)
        else:
            self.run_bg(lambda: self.engine.start(), after=self._after_start)

    def _after_start(self, res) -> None:
        if res is True:
            self.notify("加速已启动", f"{self.engine.snapshot().get('mode_label', '')} · 已连接最快线路")
        elif isinstance(res, Exception):
            self.notify("启动失败", str(res)[:90])
        # 失败时引擎状态为 error，由 _apply_snap 的状态跃迁统一提示

    def _after_stop(self, res) -> None:
        if res is not False:
            self.notify("已停止加速", "系统设置已还原")

    def on_mode_changed(self) -> None:
        """设置页切换加速模式后调用。"""
        if self.engine.state == "running":
            def worker():
                self.engine.stop()
                return self.engine.start()

            self.run_bg(worker, after=lambda res: self.notify("模式已切换", "加速已按新模式重启" if res is True else "重启失败，请查看日志"))
        else:
            self.notify("已切换模式", "下次加速时生效")

    def refresh_lines(self) -> None:
        def worker():
            self.engine.refresh_lines_now()
            return True

        def after(_res):
            self.mgr.bump("lines_tested", 1)

        self.run_bg(worker, after=after)

    def install_certificate(self) -> None:
        self.notify("正在安装根证书", "如弹出 Windows 确认框请点「是」")

        def after(ok):
            if ok is True:
                self.notify("根证书已信任", "已启用完整加速能力（MITM / hosts / DNS）")
            elif isinstance(ok, Exception):
                self.notify("证书安装失败", str(ok)[:90])
            else:
                self.notify("证书安装未完成", "可到「设置 → 证书与安全」查看状态并重试")

        self.run_bg(self.engine.install_cert, after=after)

    def uninstall_certificate(self) -> None:
        def after(ok):
            self.notify("根证书已移除" if ok else "移除未完成", "需要时可在设置中重新安装")

        self.run_bg(self.engine.uninstall_cert, after=after)

    def apply_pet_settings(self) -> None:
        enabled = bool(self.settings.get("pet_enabled", True))
        if enabled and self.pet is None:
            self._create_pet()
        if self.pet is not None:
            if enabled:
                self.pet.set_size_key(str(self.settings.get("pet_size") or "m"))
                self.pet.start()
            else:
                self.pet.stop()

    def _create_pet(self) -> None:
        pos = None
        raw = str(self.settings.get("pet_pos") or "").strip()
        if raw:
            try:
                parts = [int(float(p)) for p in raw.split(",")]
                if len(parts) >= 2:
                    pos = (parts[0], parts[1])
            except ValueError:
                pos = None
        self.pet = PetWindow(str(self.settings.get("pet_size") or "m"), pos=pos)
        self.pet.clicked_pet.connect(lambda: self.mgr.bump("pet_clicks", 1))
        self.pet.open_main_requested.connect(self.show_main)
        self.pet.hide_requested.connect(self._hide_pet_from_menu)
        self.pet.quit_requested.connect(self.quit_app)
        self.pet.toggle_accel_requested.connect(self.toggle_accel)
        self.pet.tool_requested.connect(self.open_tool)
        self.pet.moved.connect(self._on_pet_moved)

    def open_tool(self, key: str) -> None:
        """打开主界面 → 小工具页并切到指定工具（供桌宠 / 托盘右键菜单调用）。"""
        self.show_main()
        self.set_page(3)
        try:
            self.tools_page.show_tool(str(key))
        except Exception:
            pass

    def _on_pet_moved(self, x: int, y: int) -> None:
        self.settings["pet_pos"] = f"{x},{y}"
        self.save_settings()

    def _hide_pet_from_menu(self) -> None:
        self.settings["pet_enabled"] = False
        self.save_settings()
        if self.pet is not None:
            self.pet.stop()
        # 通知设置页开关状态
        try:
            self.settings_page.sw_pet.set_checked(False)
        except Exception:
            pass

    def apply_api_settings(self) -> None:
        enabled = bool(self.settings.get("api_enabled", True))
        api = getattr(self.engine, "api", None)
        if api is None:
            return
        if enabled:
            self.run_bg(lambda: self.engine._submit(api.start(), 10.0))
        else:
            self.run_bg(lambda: self.engine._submit(api.stop(), 10.0))

    def open_data_dir(self) -> None:
        try:
            config.HOME_DIR.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(config.HOME_DIR)))
        except Exception:
            pass

    def save_settings(self) -> None:
        try:
            settings_mod.save(self.settings)
        except Exception:
            pass

    # ══════════════════ 提示 ══════════════════
    def notify(self, title: str, text: str = "") -> None:
        msg = f"{title} · {text}" if text else title
        shown = False
        try:
            shown = self.tray.notify(title, text)
        except Exception:
            shown = False
        if not shown:
            self.toast(msg)

    def toast(self, text: str, ms: int = 2800) -> None:
        if self._toast is None or self.root is None:
            return
        c = theme.colors()
        self._toast.setStyleSheet(
            f"background: {c['text']}; color: {c['window']}; border-radius: 12px; padding: 8px 16px; font-size: 12.5px; font-weight: 600;"
        )
        self._toast.setText(text)
        self._toast.adjustSize()
        self._place_toast()
        self._toast.setVisible(True)
        self._toast.raise_()
        self._toast_timer.start(max(1200, int(ms)))

    def _hide_toast(self) -> None:
        if self._toast is not None:
            self._toast.setVisible(False)

    def _place_toast(self) -> None:
        if self._toast is None or self.root is None:
            return
        w = min(self._toast.sizeHint().width() + 8, self.root.width() - 60)
        self._toast.setFixedWidth(max(120, w))
        x = (self.root.width() - self._toast.width()) // 2
        y = self.root.height() - self._toast.height() - 30
        self._toast.move(x, max(8, y))

    # ══════════════════ 窗口显示 / 关闭 / 退出 ══════════════════
    def show_main(self) -> None:
        if self._closing:
            return
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        self.request_snapshot()

    def closeEvent(self, ev) -> None:
        self._save_geometry()
        self.save_settings()
        if self.tray is not None and getattr(self.tray, "available", False) and not self._quitting:
            ev.ignore()
            self.hide()
            if not self._hidden_hint_shown:
                self._hidden_hint_shown = True
                try:
                    self.tray.notify("Orbit 仍在后台运行", "点击托盘图标可重新打开；右键菜单里可以退出。")
                except Exception:
                    pass
            return
        ev.accept()
        self.quit_app()

    def quit_app(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._quitting = True
        self._save_geometry()
        self.save_settings()
        try:
            self._tick_timer.stop()
            self._fast_timer.stop()
            self._sys_theme_timer.stop()
        except Exception:
            pass
        try:
            if self.pet is not None:
                self.pet.stop()
        except Exception:
            pass
        try:
            self.tray.stop()
        except Exception:
            pass
        try:
            self.engine.remove_listener(self._engine_event_cb)
        except Exception:
            pass
        self.hide()
        QApplication.processEvents()
        try:
            self.engine.shutdown()
        except Exception:
            pass
        self.app.quit()