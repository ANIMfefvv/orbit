"""界面通用小工具：格式化函数、徽章绘制、提示条。"""
from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from . import icons, theme

TIER_COLORS = {
    "bronze": ("#C98A5B", "#E7B28A"),
    "silver": ("#98A2B3", "#CBD3DF"),
    "gold": ("#F0B23C", "#FFD67E"),
    "diamond": ("#6F7CFF", "#B39CFF"),
}

TIER_RANK = {"bronze": 0, "silver": 1, "gold": 2, "diamond": 3}


def TIER_ORDER_SAFE(tier: str) -> int:
    return TIER_RANK.get(tier, 0)


def fmt_bytes(n: float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(n)} B"
            return f"{n:.1f} {unit}" if n < 100 else f"{n:.0f} {unit}"
        n /= 1024.0
    return "0 B"


def fmt_duration(seconds: float) -> str:
    s = int(max(0, seconds or 0))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f"{h} 小时 {m} 分"
    if m:
        return f"{m} 分 {sec} 秒"
    return f"{sec} 秒"


def fmt_clock(seconds: float) -> str:
    s = int(max(0, seconds or 0))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def fmt_progress_goal(item: dict) -> str:
    """把成就进度显示成人类可读的短文本，比如 3.2 / 10 MB、120 / 600 分钟。"""
    cur = float(item.get("current") or 0)
    goal = float(item.get("goal") or 1)
    metric = item.get("metric")
    unit = item.get("unit") or ""
    if metric == "seconds":
        if goal >= 3600:
            return f"{cur / 3600:.1f} / {goal / 3600:.0f} 小时"
        return f"{cur / 60:.1f} / {goal / 60:.0f} 分钟"
    if metric == "bytes":
        return f"{cur:.1f} / {goal:.0f} MB"
    c = int(cur) if cur >= 100 or cur == int(cur) else round(cur, 1)
    return f"{c} / {int(goal)} {unit}".strip()


def badge_pixmap(icon_name: str, tier: str, size: int = 56, locked: bool = False, dpr: float = 2.0) -> QPixmap:
    """画一枚圆形渐变徽章（已解锁彩色 / 未解锁灰色）。"""
    c1, c2 = TIER_COLORS.get(tier, TIER_COLORS["bronze"])
    w = int(size * dpr)
    pm = QPixmap(w, w)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    if locked:
        c1, c2 = "#B9BDC7", "#D8DBE2"
    rect = QRectF(2 * dpr, 2 * dpr, w - 4 * dpr, w - 4 * dpr)
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0, QColor(c1))
    g.setColorAt(1, QColor(c2))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawEllipse(rect)
    # 内圈高光
    inner = rect.adjusted(3 * dpr, 3 * dpr, -3 * dpr, -3 * dpr)
    rg = QRadialGradient(inner.center().x() - inner.width() * 0.18, inner.center().y() - inner.height() * 0.22, inner.width() * 0.75)
    rg.setColorAt(0, QColor(255, 255, 255, 70))
    rg.setColorAt(1, QColor(255, 255, 255, 0))
    p.setBrush(rg)
    p.drawEllipse(inner)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 90), 1.2 * dpr))
    p.drawEllipse(inner)
    # 图标
    col = "#FFFFFF" if not locked else "rgba(255,255,255,0.85)"
    glyph_size = int(size * 0.46)
    glyph = icons.pixmap(icon_name, "#FFFFFF", glyph_size, 1.9)
    p.setOpacity(0.96 if not locked else 0.9)
    p.drawPixmap(int((w - glyph.width()) / 2), int((w - glyph.height()) / 2), glyph)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def badge_icon(icon_name: str, tier: str, size: int = 56, locked: bool = False) -> QIcon:
    return QIcon(badge_pixmap(icon_name, tier, size, locked))


class Banner(QFrame):
    """页内提示条（带图标 + 文案 + 可选按钮）。"""

    def __init__(self, text: str, kind: str = "warn", buttons: list[tuple[str, object, str]] | None = None, parent=None):
        super().__init__(parent)
        c = theme.colors()
        bg = c["warn_soft"] if kind == "warn" else c["accent_soft"]
        border = "rgba(255,159,10,0.35)" if kind == "warn" else "rgba(91,108,249,0.35)"
        self.setStyleSheet(f"QFrame {{ background: {bg}; border: 1px solid {border}; border-radius: 12px; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 12, 10)
        lay.setSpacing(10)
        ico = QLabel()
        ico.setPixmap(icons.pixmap("warning" if kind == "warn" else "info", c["warn"] if kind == "warn" else c["accent"], 18))
        lay.addWidget(ico, 0, Qt.AlignTop)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setStyleSheet(f"color: {c['text']}; font-size: 12.5px;")
        lay.addWidget(self.label, 1)
        for caption, cb, cls in buttons or []:
            b = QPushButton(caption)
            b.setProperty("class", cls or "")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(cb)
            lay.addWidget(b, 0, Qt.AlignVCenter)


class Metric(QWidget):
    """小指标块：图标 + 数值 + 说明（用于仪表盘）。"""

    def __init__(self, icon_name: str, label: str, value: str = "0", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        col = theme.colors()["accent"]
        ico = QLabel()
        ico.setFixedSize(34, 34)
        ico.setAlignment(Qt.AlignCenter)
        ico.setStyleSheet(f"background: {theme.colors()['accent_soft']}; border-radius: 10px;")
        ico.setPixmap(icons.pixmap(icon_name, col, 18))
        lay.addWidget(ico)
        txt = QWidget()
        v = QHBoxLayout(txt)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.setAlignment(Qt.AlignVCenter)
        self.value_lbl = QLabel(value)
        self.value_lbl.setStyleSheet("font-size: 16px; font-weight: 700;")
        self.label_lbl = QLabel(label)
        self.label_lbl.setProperty("class", "muted")
        v.addWidget(self.value_lbl)
        v.addWidget(self.label_lbl)
        v.addStretch(1)
        lay.addWidget(txt, 1)

    def set_value(self, text: str) -> None:
        self.value_lbl.setText(text)


def ring_pixmap(size: int, progress: float, accent: str, accent2: str, track: str, width: float = 8.0, dpr: float = 2.0) -> QPixmap:
    """圆环进度图（工具页番茄钟/倒计时用）。"""
    w = int(size * dpr)
    pm = QPixmap(w, w)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    m = width * dpr / 2 + 2
    rect = QRectF(m, m, w - 2 * m, w - 2 * m)
    pen = QPen(QColor(track), width * dpr)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.drawEllipse(rect)
    prog = max(0.0, min(1.0, float(progress)))
    if prog > 0:
        g = QLinearGradient(rect.topLeft(), rect.bottomRight())
        g.setColorAt(0, QColor(accent))
        g.setColorAt(1, QColor(accent2))
        pen2 = QPen(g, width * dpr)
        pen2.setCapStyle(Qt.RoundCap)
        p.setPen(pen2)
        span = int(-prog * 360 * 16)
        p.drawArc(rect, 90 * 16, span)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * max(0.0, min(1.0, t))


def ease_out(t: float) -> float:
    return 1 - (1 - max(0.0, min(1.0, t))) ** 3


__all__ = [
    "fmt_bytes",
    "fmt_duration",
    "fmt_clock",
    "fmt_progress_goal",
    "badge_pixmap",
    "badge_icon",
    "Banner",
    "Metric",
    "ring_pixmap",
    "lerp",
    "ease_out",
    "TIER_COLORS",
]