"""星灵小机器人 · 桌面宠物（原创形象，纯矢量绘制，无外部素材依赖）。

轻量设计：单个 40ms 定时器 + QPainter 直接绘制，无阴影特效、无 Web 引擎；
窗口透明、无边框、置顶、不抢焦点。点击互动 / 双击打开主界面 / 拖动移动 / 右键菜单。
"""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from . import icons, theme

SIZES = {"s": 84, "m": 108, "l": 140}
# 右键菜单「小工具」子菜单：(工具键, 名称, 图标)
QUICK_TOOLS = [
    ("pomodoro", "番茄钟", "tomato"),
    ("stopwatch", "秒表", "timer"),
    ("countdown", "倒计时", "hourglass"),
    ("clock", "时钟", "clock"),
    ("alarm", "闹钟", "alarm"),
]
MARGIN = 22
BUBBLE_H = 40

# 台词库
_LINES = {
    "stopped": ["要我帮你加速吗？点一下大按钮就好～", "现在走的是原始通道，有点慢吞吞呢", "准备好了随时叫我！", "轨道已就位，等待点火 ✦"],
    "running": ["轨道畅通！冲呀～", "已经帮你连上最快的线路啦", "放心刷 GitHub 吧，交给我！", "加速中，别关掉我哦～"],
    "error": ["唔…好像出了点小问题", "快速通道没接上，去看看首页提示吧", "别担心，我陪你一起排查"],
    "sleeping": ["Zzz… 有事戳我一下", "小憩中…呼噜呼噜…"],
    "idle": ["我在呢！", "今天也要元气满满哦 ✦", "戳我干嘛呀～", "双击我可以打开主界面哦", "要专注一会儿吗？番茄钟在等你"],
}


class PetWindow(QWidget):
    clicked_pet = Signal()
    open_main_requested = Signal()
    hide_requested = Signal()
    quit_requested = Signal()
    toggle_accel_requested = Signal()
    tool_requested = Signal(str)  # 右键菜单 → 小工具（pomodoro/stopwatch/countdown/clock/alarm）
    moved = Signal(int, int)

    def __init__(self, size_key: str = "m", pos: tuple[int, int] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setWindowTitle("星灵 · 桌宠")
        self.setCursor(Qt.OpenHandCursor)
        self.size_key = size_key if size_key in SIZES else "m"
        self._apply_size()

        self.state = "stopped"         # stopped | running | starting | stopping | error
        self.mood = "normal"           # normal | happy | sleep
        self._phase = 0.0
        self._blink = 0.0
        self._next_blink = 2.0 + random.random() * 3.0
        self._bubble = ""
        self._bubble_until = 0.0
        self._press_pos: QPoint | None = None
        self._drag_start: QPoint | None = None
        self._dragging = False
        self._last_click = 0.0
        self._sleep_after = time.monotonic() + 120.0
        self._last_move = time.monotonic()

        if pos is not None:
            self.move(int(pos[0]), int(pos[1]))

        self._timer = QTimer(self)
        self._timer.setInterval(40)  # 25 fps，足够顺滑且开销极低
        self._timer.timeout.connect(self._tick)

    # ───────── 几何 ─────────
    def _apply_size(self) -> None:
        self._s = SIZES.get(self.size_key, 108)
        self.setFixedSize(self._s + MARGIN * 2, self._s + MARGIN * 2 + BUBBLE_H)

    def set_size_key(self, key: str) -> None:
        if key not in SIZES or key == self.size_key:
            return
        # 保持右下角锚点不变
        old = self.geometry()
        cx = old.center().x()
        by = old.bottom()
        self.size_key = key
        self._apply_size()
        self.move(cx - self.width() // 2, by - self.height())
        self.moved.emit(self.x(), self.y())
        self.update()

    def body_rect(self) -> QRectF:
        s = float(self._s)
        return QRectF(MARGIN, MARGIN + BUBBLE_H, s, s)

    # ───────── 外部状态 ─────────
    def set_state(self, state: str, mode_label: str = "") -> None:
        if state == self.state:
            return
        self.state = state
        if state in ("running", "error"):
            self.mood = "normal" if state == "running" else "normal"
            self._sleep_after = time.monotonic() + 120.0
        if state == "running":
            self.say(random.choice(_LINES["running"]), 3.5)
        elif state == "error":
            self.say(random.choice(_LINES["error"]), 4.0)
        self.update()

    def say(self, text: str, seconds: float = 4.0) -> None:
        self._bubble = text
        self._bubble_until = time.monotonic() + seconds
        self.mood = "happy"
        self.update()

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
        self.show()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    # ───────── 动画 ─────────
    def _tick(self) -> None:
        if not self.isVisible():
            return
        dt = 0.04
        now = time.monotonic()
        speed = 0.10 if self.state in ("running", "starting", "stopping") else 0.045
        self._phase = (self._phase + speed * dt * 25) % 1.0
        # 眨眼
        self._next_blink -= dt
        if self._next_blink <= 0 and self._blink <= 0:
            self._blink = 0.16
            self._next_blink = 2.2 + random.random() * 3.8
        if self._blink > 0:
            self._blink = max(0.0, self._blink - dt)
        # 久不操作 → 打盹
        if self.state not in ("running", "starting", "stopping") and self.mood != "sleep" and now - self._last_move > 120:
            self.mood = "sleep"
        # 气泡过期
        if self._bubble and now > self._bubble_until:
            self._bubble = ""
            if self.mood == "happy":
                self.mood = "normal"
        self.update()

    # ───────── 交互 ─────────
    def enterEvent(self, ev) -> None:
        self._last_move = time.monotonic()
        if self.mood == "sleep":
            self.mood = "normal"

    def mousePressEvent(self, ev) -> None:
        self._last_move = time.monotonic()
        if ev.button() == Qt.LeftButton:
            self._press_pos = ev.globalPosition().toPoint()
            self._drag_start = QPoint(self.x(), self.y())
            self._dragging = False
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, ev) -> None:
        if self._press_pos is None or self._drag_start is None:
            return
        gp = ev.globalPosition().toPoint()
        delta = gp - self._press_pos
        if not self._dragging and (abs(delta.x()) > 4 or abs(delta.y()) > 4):
            self._dragging = True
        if self._dragging:
            self.move(self._drag_start + delta)

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() != Qt.LeftButton:
            return
        self.setCursor(Qt.OpenHandCursor)
        was_drag = self._dragging
        self._press_pos = None
        self._drag_start = None
        self._dragging = False
        if was_drag:
            self._clamp_to_screen()
            self.moved.emit(self.x(), self.y())
            return
        now = time.monotonic()
        if now - self._last_click < 0.32:
            # 双击 → 打开主界面
            self._last_click = 0.0
            self.open_main_requested.emit()
            return
        self._last_click = now
        self._last_move = now
        self.mood = "happy"
        pool = _LINES["running"] if self.state == "running" else _LINES["error"] if self.state == "error" else _LINES["idle"]
        self.say(random.choice(pool), 3.2)
        self.clicked_pet.emit()

    def _clamp_to_screen(self) -> None:
        scr = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        if scr is None:
            return
        g = scr.availableGeometry()
        x = max(g.left() - MARGIN, min(self.x(), g.right() - self.width() + MARGIN))
        y = max(g.top() - BUBBLE_H, min(self.y(), g.bottom() - self.height() + MARGIN))
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    def contextMenuEvent(self, ev) -> None:
        self._last_move = time.monotonic()
        self._build_menu().exec(ev.globalPos())

    def _build_menu(self) -> QMenu:
        c = theme.colors()
        col = c["text2"]
        menu = QMenu(self)
        theme.style_menu(menu)

        def action(parent, text: str, icon_name: str, slot) -> None:
            a = parent.addAction(icons.icon(icon_name, col, 16), text)
            a.triggered.connect(lambda _checked=False, _fn=slot: _fn())

        running = self.state == "running"
        action(menu, "打开 Orbit", "home", self.open_main_requested.emit)
        action(menu, "停止加速" if running else "立即加速", "power", self.toggle_accel_requested.emit)
        sub = menu.addMenu(icons.icon("timer", col, 16), "小工具")
        theme.style_menu(sub)
        for key, label, icon_name in QUICK_TOOLS:
            action(sub, label, icon_name, lambda k=key: self.tool_requested.emit(k))
        menu.addSeparator()
        action(menu, "隐藏桌宠", "eye", self.hide_requested.emit)
        action(menu, "退出 Orbit", "close", self.quit_requested.emit)
        return menu

    # ───────── 绘制 ─────────
    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        s = float(self._s)
        bx, by = float(MARGIN), float(MARGIN + BUBBLE_H)
        t = self._phase
        running = self.state == "running"
        busy = self.state in ("starting", "stopping")
        error = self.state == "error"
        sleeping = self.mood == "sleep" and not running

        # 悬浮上下波动
        bob = math.sin(t * 6.283 * 2) * (2.2 if not sleeping else 1.0)
        if sleeping:
            bob = math.sin(t * 6.283) * 1.0
        p.save()
        p.translate(bx, by + bob)

        # ── 地面投影 ──
        sh = QRadialGradient(s * 0.5, s * 0.97, s * 0.36)
        sh.setColorAt(0.0, QColor(0, 0, 0, 58))
        sh.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(sh)
        p.drawEllipse(QRectF(s * 0.14, s * 0.86, s * 0.72, s * 0.16))

        # ── 绕身轨道环 ──
        ring_col = QColor("#34D399") if running else (QColor("#F87171") if error else QColor(theme.colors()["accent2"]))
        ring_col.setAlpha(200)
        pen = QPen(ring_col, max(2.0, s * 0.022))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.save()
        p.translate(s * 0.5, s * 0.50)
        p.rotate(-22 + (t * 360 * (2 if running else 0.5)))
        p.drawArc(QRectF(-s * 0.52, -s * 0.17, s * 0.96, s * 0.34), 0, 250 * 16)
        # 轨道上的小星点
        ang = math.radians(t * 360)
        px = math.cos(ang) * s * 0.46
        py = math.sin(ang) * s * 0.15
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FF7AD9"))
        p.drawEllipse(QPointF(px, py), s * 0.035, s * 0.035)
        p.restore()

        # ── 天线 ──
        ax = s * 0.5
        p.setPen(QPen(QColor(theme.colors()["accent"]), max(2.0, s * 0.024)))
        p.drawLine(QPointF(ax, s * 0.30), QPointF(ax + math.sin(t * 6.283) * 2, s * 0.155))
        glow = 0.55 + 0.45 * math.sin(t * 6.283 * (3 if running else 1))
        ball = QColor("#FF7AD9") if not error else QColor("#F87171")
        ga = QColor(ball)
        ga.setAlpha(int(70 * glow))
        p.setPen(Qt.NoPen)
        p.setBrush(ga)
        p.drawEllipse(QPointF(ax, s * 0.145), s * 0.085, s * 0.085)
        p.setBrush(ball)
        p.drawEllipse(QPointF(ax, s * 0.145), s * 0.05, s * 0.05)

        # ── 小脚 ──
        p.setBrush(QColor("#3E4AA8"))
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.80, s * 0.17, s * 0.10), s * 0.05, s * 0.05)
        p.drawRoundedRect(QRectF(s * 0.57, s * 0.80, s * 0.17, s * 0.10), s * 0.05, s * 0.05)

        # ── 身体（圆角胶囊，星蓝→紫渐变）──
        body = QRectF(s * 0.15, s * 0.27, s * 0.70, s * 0.58)
        g = QLinearGradient(body.topLeft(), body.bottomRight())
        if error:
            g.setColorAt(0, QColor("#8B93B8"))
            g.setColorAt(1, QColor("#B7BDD6"))
        else:
            g.setColorAt(0, QColor("#5B6CF9"))
            g.setColorAt(1, QColor("#8C94FF"))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(body, s * 0.24, s * 0.24)
        # 顶部高光
        hl = QLinearGradient(body.topLeft(), body.topLeft() + QPointF(0, body.height() * 0.5))
        hl.setColorAt(0, QColor(255, 255, 255, 60))
        hl.setColorAt(1, QColor(255, 255, 255, 0))
        p.setBrush(hl)
        p.drawRoundedRect(body.adjusted(s * 0.03, s * 0.025, -s * 0.03, -body.height() * 0.5), s * 0.21, s * 0.21)

        # ── 面罩 ──
        visor = QRectF(s * 0.24, s * 0.37, s * 0.52, s * 0.32)
        p.setBrush(QColor("#171A3A"))
        p.drawRoundedRect(visor, s * 0.15, s * 0.15)
        # 面罩内星点
        p.setBrush(QColor(140, 148, 255, 70))
        p.drawEllipse(QPointF(s * 0.30, s * 0.425), s * 0.012, s * 0.012)
        p.drawEllipse(QPointF(s * 0.72, s * 0.55), s * 0.010, s * 0.010)

        # ── 眼睛 ──
        eye_col = QColor("#7DF9FF")
        if running:
            eye_col = QColor("#7DFFB0")
        elif error:
            eye_col = QColor("#FFB4A8")
        elif busy:
            eye_col = QColor("#FFE27A")
        lx, rx, ey = s * 0.385, s * 0.615, s * 0.525
        ew, eh = s * 0.058, s * 0.075
        blink = self._blink > 0
        p.setPen(Qt.NoPen)
        # 眼睛外发光
        for cx in (lx, rx):
            gl = QRadialGradient(cx, ey, eh * 2.1)
            ga = QColor(eye_col)
            ga.setAlpha(80)
            gl.setColorAt(0, ga)
            gl.setColorAt(1, QColor(eye_col.red(), eye_col.green(), eye_col.blue(), 0))
            p.setBrush(gl)
            p.drawEllipse(QPointF(cx, ey), eh * 2.1, eh * 2.1)
        p.setBrush(eye_col)
        if sleeping or blink:
            # 闭眼：一条弯弯的线
            pen = QPen(eye_col, max(2.0, s * 0.026))
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            for cx in (lx, rx):
                path = QPainterPath()
                path.moveTo(cx - ew * 1.4, ey)
                path.quadTo(cx, ey + eh * 1.1, cx + ew * 1.4, ey)
                p.drawPath(path)
        elif self.mood == "happy" or running:
            # 开心弯眼 ^ ^
            pen = QPen(eye_col, max(2.2, s * 0.03))
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            for cx in (lx, rx):
                path = QPainterPath()
                path.moveTo(cx - ew * 1.4, ey + eh * 0.5)
                path.quadTo(cx, ey - eh * 1.2, cx + ew * 1.4, ey + eh * 0.5)
                p.drawPath(path)
        else:
            # 睁眼：圆角竖椭圆 + 高光
            for cx in (lx, rx):
                p.setPen(Qt.NoPen)
                p.setBrush(eye_col)
                p.drawRoundedRect(QRectF(cx - ew, ey - eh, ew * 2, eh * 2), ew, ew)
                p.setBrush(QColor(255, 255, 255, 220))
                p.drawEllipse(QPointF(cx - ew * 0.35, ey - eh * 0.4), ew * 0.42, ew * 0.42)

        # ── 腮红 ──
        blush = QColor("#FF7AD9")
        blush.setAlpha(95)
        p.setBrush(blush)
        p.drawEllipse(QPointF(s * 0.305, s * 0.615), s * 0.035, s * 0.020)
        p.drawEllipse(QPointF(s * 0.695, s * 0.615), s * 0.035, s * 0.020)

        # ── 胸口能量环 ──
        ccol = QColor("#34D399") if running else (QColor("#F87171") if error else QColor("#FFFFFF"))
        ccol.setAlpha(235 if running else 150)
        pen = QPen(ccol, max(2.0, s * 0.028))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        cr = s * 0.045
        crect = QRectF(s * 0.5 - cr, s * 0.745 - cr, cr * 2, cr * 2)
        p.drawArc(crect, 90 * 16, int(-(0.25 + 0.75 * (0.5 + 0.5 * math.sin(t * 6.283 * 2))) * 360 * 16 if running else -360 * 16 * 0.6))

        # ── 睡眠 Zzz ──
        if sleeping:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.colors()["text2"]))
            f = QFont(self.font())
            f.setPointSizeF(max(8.0, s * 0.075))
            f.setBold(True)
            p.setFont(f)
            zx = s * 0.80 + math.sin(t * 6.283) * 3
            zy = s * 0.22 - (t * 10 % 6)
            p.setPen(QColor(theme.colors()["text2"]))
            p.drawText(QRectF(zx, zy, s * 0.3, s * 0.2), Qt.AlignLeft | Qt.AlignVCenter, "z")
            p.setPen(QColor(theme.colors()["text3"]))
            p.drawText(QRectF(zx + s * 0.1, zy - s * 0.11, s * 0.3, s * 0.2), Qt.AlignLeft | Qt.AlignVCenter, "Z")
        p.restore()

        # ── 对话气泡 ──
        if self._bubble:
            self._paint_bubble(p)

        # ── 运行小光点（加速时的环绕星星）──
        if running:
            p.setPen(Qt.NoPen)
            for i in range(3):
                a = (t * 2 + i / 3.0) * math.tau
                r = s * 0.56
                cx = bx + s * 0.5 + math.cos(a) * r
                cy = by + s * 0.50 + math.sin(a) * r * 0.55 + bob
                col = (QColor("#7DFFB0"), QColor("#FFE27A"), QColor("#7DF9FF"))[i]
                col.setAlpha(int(120 + 100 * math.sin(a * 2)))
                p.setBrush(col)
                sz = s * 0.022
                p.drawEllipse(QPointF(cx, cy), sz, sz)
        p.end()

    def _paint_bubble(self, p: QPainter) -> None:
        c = theme.colors()
        f = QFont(self.font())
        f.setPointSizeF(9.2)
        f.setWeight(QFont.Medium)
        p.setFont(f)
        fm = p.fontMetrics()
        max_w = max(self.width() - 8, 120)
        text = self._bubble
        br = fm.boundingRect(0, 0, max_w - 22, 200, Qt.AlignHCenter | Qt.TextWordWrap, text)
        w = min(max_w, br.width() + 24)
        h = min(BUBBLE_H + 6, br.height() + 12)
        x = (self.width() - w) / 2.0
        y = 2.0
        rect = QRectF(x, y, w, h)
        path = QPainterPath()
        path.addRoundedRect(rect, 12, 12)
        # 小尾巴（指向机器人头顶）
        ax = self.width() / 2.0
        tail = QPainterPath()
        tail.moveTo(ax - 6, rect.bottom() - 0.5)
        tail.lineTo(ax, rect.bottom() + 7)
        tail.lineTo(ax + 6, rect.bottom() - 0.5)
        tail.closeSubpath()
        path = path.united(tail)
        p.setPen(QPen(QColor(c["border_strong"]), 1.0))
        p.setBrush(QColor(c["card"]))
        p.drawPath(path)
        p.setPen(QColor(c["text"]))
        p.drawText(rect, Qt.AlignCenter | Qt.TextWordWrap, text)