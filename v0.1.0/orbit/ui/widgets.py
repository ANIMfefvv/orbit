"""通用界面组件：卡片、开关、分段控件、圆形加速按钮、统计数字等。"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Property, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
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
    """首页大圆形加速按钮：星蓝紫渐变 + 光环 + 呼吸动画。"""

    clicked = Signal()

    def __init__(self, parent=None, size: int = 176):
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size + 36, size + 36)
        self.setCursor(Qt.PointingHandCursor)
        self.state = "stopped"  # stopped | starting | running | stopping | error
        self._phase = 0.0
        self._pulse = 0.0
        self._hover = False

    def set_state(self, state: str) -> None:
        self.state = state
        self.update()

    def tick(self) -> None:
        """由外层定时器驱动动画（窗口可见时才走，最低开销）。"""
        running = self.state in ("running", "starting", "stopping")
        self._phase = (self._phase + (0.045 if running else 0.018)) % 1.0
        if running:
            self._pulse = (self._pulse + 0.02) % 1.0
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