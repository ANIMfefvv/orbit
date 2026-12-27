"""通用界面组件：卡片、开关、分段控件、圆形加速按钮、统计数字、可省略文本等。"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, QTimer, Property, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import theme


class Card(QFrame):
    def __init__(self, parent=None, cls: str = "card"):
        super().__init__(parent)
        self.setProperty("class", cls)
        self.setStyleSheet(f"QFrame {{ }}")  # 具体样式由全局 QSS 的 .card 选择器命中
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._cls = cls

    def refresh_style(self) -> None:
        self.style().unpolish(self)
        self.style().polish(self)


class HLine(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setStyleSheet(f"background: {theme.colors()['border']}; border: none;")

    def refresh_style(self) -> None:
        self.setStyleSheet(f"background: {theme.colors()['border']}; border: none;")


class ElidedLabel(QLabel):
    """单行文本：宽度不足时自动以省略号收尾，不再把父布局的最小宽度撑破。

    - 通过 setText() 设置完整文本（tooltip 自动显示完整内容）；
    - 水平方向 SizePolicy 为 Ignored，布局可以把它压缩到任意宽度。
    """

    def __init__(self, text: str = "", mode: Qt.TextElideMode = Qt.ElideRight, parent=None):
        super().__init__(parent)
        self._full_text = ""
        self._elide_mode = mode
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(16)
        self.setText(text or "")

    def setText(self, text: str) -> None:  # noqa: N802 - Qt 命名
        self._full_text = str(text or "")
        self._apply_elide()

    def text(self) -> str:  # noqa: N802
        return self._full_text

    def full_text(self) -> str:
        return self._full_text

    def _apply_elide(self) -> None:
        avail = max(16, self.width() - 2)
        shown = self.fontMetrics().elidedText(self._full_text, self._elide_mode, avail)
        super().setText(shown)
        self.setToolTip(self._full_text if shown != self._full_text else "")

    def resizeEvent(self, ev) -> None:  # noqa: N802
        super().resizeEvent(ev)
        self._apply_elide()

    def changeEvent(self, ev) -> None:  # noqa: N802
        super().changeEvent(ev)
        # 字体 / 样式变化后重新计算省略（避免 _apply_elide 递归触发本身）
        if ev.type() in (ev.Type.FontChange, ev.Type.StyleChange):
            self._apply_elide()


class UnitSpin(QWidget):
    """数字输入框 + 框外单位（如「时 / 分 / 秒 / ms」）。

    单位是独立标签，不在输入框里：全选、复制、输入数字时都不会带出单位文字。
    """

    def __init__(self, unit: str, parent=None, width: int = 92):
        super().__init__(parent)
        hl = QHBoxLayout(self)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        self.spin = QSpinBox()
        self.spin.setFixedWidth(width)
        self.spin.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        hl.addWidget(self.spin)
        self.unit = QLabel(unit)
        self.unit.setProperty("class", "muted")
        self.unit.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        hl.addWidget(self.unit)

    def value(self) -> int:
        return self.spin.value()

    def setValue(self, v: int) -> None:  # noqa: N802
        self.spin.setValue(v)


class ToggleSwitch(QAbstractButton):
    """macOS 风格滑动开关（40×24）。"""

    def __init__(self, parent=None, checked: bool = False):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(42, 26)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def get_knob(self) -> float:
        return self._pos

    def set_knob(self, v: float) -> None:
        self._pos = v
        self.update()

    knob = Property(float, get_knob, set_knob)

    def paintEvent(self, _ev) -> None:
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        radius = r.height() / 2
        if self.isEnabled():
            off_bg = QColor(c["border_strong"])
        else:
            off_bg = QColor(c["border"])
        on_col = QColor(c["accent"])
        t = self._pos
        bg = QColor(
            int(off_bg.red() + (on_col.red() - off_bg.red()) * t),
            int(off_bg.green() + (on_col.green() - off_bg.green()) * t),
            int(off_bg.blue() + (on_col.blue() - off_bg.blue()) * t),
        )
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, radius, radius)
        d = r.height() - 4
        x = r.left() + 2 + (r.width() - d - 4) * t
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, r.top() + 2, d, d))
        p.end()


class Segmented(QWidget):
    """macOS 分段控件。"""

    changed = Signal(int)

    def __init__(self, items: list[str], parent=None, current: int = 0):
        super().__init__(parent)
        self.setObjectName("segmented")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.buttons: list[QPushButton] = []
        for i, text in enumerate(items):
            b = QPushButton(text)
            b.setProperty("class", "segment")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, idx=i: self.set_current(idx, emit=True))
            lay.addWidget(b)
            self.buttons.append(b)
        self.set_current(current if 0 <= current < len(items) else 0)

    def set_current(self, idx: int, emit: bool = False) -> None:
        for i, b in enumerate(self.buttons):
            b.setChecked(i == idx)
        self._current = idx
        if emit:
            self.changed.emit(idx)

    def current(self) -> int:
        return self._current


class PowerButton(QWidget):
    """首页大圆形加速按钮：星蓝紫渐变 + 光环 + 呼吸动画。

    动画由独立的 ~60fps 定时器驱动，相位按真实时间 dt 推进，加速 / 停止时转速平滑过渡（缓动），
    仅在「加速中 / 启动中 / 停止中」且控件可见时运行，隐藏或未激活时自动停表，保持低开销。
    """

    clicked = Signal()

    RUN_REV_PER_SEC = 0.225   # 加速中：光环转速（圈/秒）
    BUSY_REV_PER_SEC = 0.36   # 启动 / 停止中：转圈稍快
    FRAME_MS = 16             # ≈60fps

    def __init__(self, parent=None, size: int = 176):
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size + 36, size + 36)
        self.setCursor(Qt.PointingHandCursor)
        self.state = "stopped"  # stopped | starting | running | stopping | error
        self._phase = 0.0
        self._pulse = 0.0
        self._speed = 0.0       # 当前转速（圈/秒），平滑趋近目标转速
        self._pulse_hz = 0.10   # 当前呼吸频率（Hz）
        self._hover = False
        self._last_t = 0.0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(self.FRAME_MS)
        self._timer.timeout.connect(self._advance)

    def set_state(self, state: str) -> None:
        self.state = state
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        active = self.state in ("running", "starting", "stopping") and self.isVisible()
        if active:
            if not self._timer.isActive():
                self._last_t = time.monotonic()
                self._timer.start()
        elif self._timer.isActive():
            self._timer.stop()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._sync_timer()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self._sync_timer()

    def tick(self) -> None:
        """兼容旧调用：动画已由内部 60fps 定时器驱动，这里只负责确认运行状态。"""
        self._sync_timer()

    def _advance(self) -> None:
        now = time.monotonic()
        dt = max(0.0, min(0.05, now - self._last_t))
        self._last_t = now
        running = self.state == "running"
        target_speed = self.RUN_REV_PER_SEC if running else self.BUSY_REV_PER_SEC
        target_pulse = 0.10 if running else 0.18
        # 指数趋近：启动 / 停止时转速与呼吸频率平滑过渡，不再突兀
        k = 1.0 - math.exp(-dt * 5.0)
        self._speed += (target_speed - self._speed) * k
        self._pulse_hz += (target_pulse - self._pulse_hz) * k
        self._phase = (self._phase + self._speed * dt) % 1.0
        self._pulse = (self._pulse + self._pulse_hz * dt) % 1.0
        self.update()

    def enterEvent(self, ev) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, ev) -> None:
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton and self.rect().contains(ev.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _ev) -> None:
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = self.width()
        cx, cy = w / 2.0, self.height() / 2.0
        R = self._size / 2.0
        running = self.state == "running"
        busy = self.state in ("starting", "stopping")
        accent = QColor(c["accent"])
        accent2 = QColor(c["accent2"])

        # 外圈光环
        ring_w = 6.0
        ring_r = R + 10
        ring_rect = QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2)
        track = QPen(QColor(c["accent"]), ring_w)
        track.setCapStyle(Qt.RoundCap)
        base_col = QColor(accent)
        base_col.setAlpha(46 if running else 26)
        p.setPen(QPen(base_col, ring_w))
        p.drawEllipse(ring_rect)
        if running:
            arc_pen = QPen(accent, ring_w)
            arc_pen.setCapStyle(Qt.RoundCap)
            grad = QLinearGradient(ring_rect.topLeft(), ring_rect.bottomRight())
            grad.setColorAt(0, accent)
            grad.setColorAt(1, accent2)
            arc_pen.setBrush(grad)
            p.setPen(arc_pen)
            start = int((-self._phase * 360) * 16)
            p.drawArc(ring_rect, start, int(110 * 16))
            p.drawArc(ring_rect, start + 180 * 16, int(110 * 16))
            # 呼吸光晕
            glow_alpha = int(26 + 30 * (0.5 + 0.5 * __import__("math").sin(self._pulse * 6.283)))
            gcol = QColor(accent)
            gcol.setAlpha(glow_alpha)
            rg = QRadialGradient(cx, cy, R + 26)
            rg.setColorAt(0.7, QColor(accent.red(), accent.green(), accent.blue(), 0))
            rg.setColorAt(0.88, gcol)
            rg.setColorAt(1, QColor(accent.red(), accent.green(), accent.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(rg)
            p.drawEllipse(QRectF(cx - R - 26, cy - R - 26, (R + 26) * 2, (R + 26) * 2))
        elif busy:
            arc_pen = QPen(accent2, ring_w)
            arc_pen.setCapStyle(Qt.RoundCap)
            p.setPen(arc_pen)
            p.drawArc(ring_rect, int(self._phase * 360 * 16), int(80 * 16))

        # 实体按钮
        body = QRectF(cx - R, cy - R, R * 2, R * 2)
        if running:
            g = QLinearGradient(body.topLeft(), body.bottomRight())
            g.setColorAt(0, accent)
            g.setColorAt(1, accent2)
            p.setBrush(g)
            p.setPen(Qt.NoPen)
        else:
            face = QColor(c["card"])
            if self._hover:
                face = QColor(c["card_alt"])
            p.setBrush(face)
            p.setPen(QPen(QColor(c["border_strong"]), 1.2))
        p.drawEllipse(body)
        # 内高光/阴影
        hl = QRectF(cx - R + 2, cy - R + 2, R * 2 - 4, R * 2 - 4)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 60 if running else 0), 1.5))
        p.drawEllipse(hl)

        # 电源图标
        from . import icons

        ic_col = "#FFFFFF" if running else c["accent"]
        pm = icons.pixmap("power", ic_col, int(R * 0.92), 2.2)
        p.drawPixmap(int(cx - R * 0.46), int(cy - R * 0.46), pm)
        p.end()


class StatBlock(QWidget):
    def __init__(self, title: str, value: str = "0", sub: str = "", parent=None, align_center: bool = False):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        if align_center:
            lay.setAlignment(Qt.AlignCenter)
        self.value_lbl = QLabel(value)
        # 注意：全局 QSS 给所有 QWidget 设了 font-size，会覆盖 setFont，因此大号数字用内联样式
        self.value_lbl.setStyleSheet("font-size: 19px; font-weight: 600;")
        self.title_lbl = QLabel(title)
        self.title_lbl.setProperty("class", "muted")
        self.sub_lbl = QLabel(sub)
        self.sub_lbl.setProperty("class", "faint")
        self.sub_lbl.setVisible(bool(sub))
        for w in (self.value_lbl, self.title_lbl, self.sub_lbl):
            w.setAlignment(Qt.AlignCenter if align_center else Qt.AlignLeft | Qt.AlignVCenter)
            w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            lay.addWidget(w)

    def set_value(self, text: str, sub: str | None = None) -> None:
        self.value_lbl.setText(text)
        if sub is not None:
            self.sub_lbl.setText(sub)
            self.sub_lbl.setVisible(bool(sub))


class SwitchRow(QWidget):
    """设置项：标题 + 说明 + 右侧开关。"""

    toggled = Signal(bool)

    def __init__(self, title: str, desc: str = "", checked: bool = False, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(12)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self.title = QLabel(title)
        self.desc = QLabel(desc)
        self.desc.setProperty("class", "muted")
        self.desc.setWordWrap(True)
        self.desc.setVisible(bool(desc))
        text_col.addWidget(self.title)
        text_col.addWidget(self.desc)
        lay.addLayout(text_col, 1)
        self.switch = ToggleSwitch(checked=checked)
        self.switch.toggled.connect(self.toggled.emit)
        lay.addWidget(self.switch, 0, Qt.AlignVCenter)

    def set_checked(self, v: bool) -> None:
        self.switch.blockSignals(True)
        self.switch.setChecked(v)
        self.switch.set_knob(1.0 if v else 0.0)
        self.switch.blockSignals(False)


def make_button(text: str, icon_name: str | None = None, cls: str = "", parent=None) -> QPushButton:
    b = QPushButton(text, parent)
    if cls:
        b.setProperty("class", cls)
    b.setCursor(Qt.PointingHandCursor)
    if icon_name:
        from . import icons

        col = "#FFFFFF" if cls == "primary" else (theme.colors()["accent"] if cls == "ghost" else theme.colors()["text"])
        b.setIcon(icons.icon(icon_name, col, 16))
        b.setIconSize(QSize(15, 15))
    return b


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            # 先脱离父级立即从画面消失，再交给事件循环销毁，避免重建瞬间新旧控件重叠
            w.setParent(None)
            w.deleteLater()
        else:
            sub = item.layout()
            if sub is not None:
                clear_layout(sub)