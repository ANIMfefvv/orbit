"""内置矢量图标：全部用 SVG 源码现场渲染（可按主题色着色，不依赖外部图标文件）。"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_STROKE = {
    "home": '<path d="M3.5 10.6 12 3.8l8.5 6.8"/><path d="M5.4 9.4V19.6a.9.9 0 0 0 .9.9h11.4a.9.9 0 0 0 .9-.9V9.4"/><path d="M9.6 20.2v-5.6h4.8v5.6"/>',
    "route": '<circle cx="6" cy="18" r="2.6"/><circle cx="18" cy="6" r="2.6"/><path d="M8.4 16.4c2.4-1.4 1.2-4.6 3.6-5.6 2.4-1 2.4-2.2 3.6-3.2"/>',
    "trophy": '<path d="M7.5 4.2h9v5.2a4.5 4.5 0 0 1-9 0V4.2z"/><path d="M7.5 6H4.6v1.3a3 3 0 0 0 3 3"/><path d="M16.5 6h2.9v1.3a3 3 0 0 1-3 3"/><path d="M12 13.9v3.6"/><path d="M8.4 20.2h7.2"/><path d="M9.6 20.2v-2.4h4.8v2.4"/>',
    "clock": '<circle cx="12" cy="12" r="8.4"/><path d="M12 7.2V12l3.2 2"/>',
    "gear": '<circle cx="12" cy="12" r="3.1"/><path d="M12 2.9v2.3M12 18.8v2.3M2.9 12h2.3M18.8 12h2.3M5.6 5.6l1.6 1.6M16.8 16.8l1.6 1.6M18.4 5.6l-1.6 1.6M7.2 16.8l-1.6 1.6"/>',
    "power": '<path d="M12 3.6v8.2"/><path d="M7.2 6.4a7.4 7.4 0 1 0 9.6 0"/>',
    "refresh": '<path d="M20 12a8 8 0 1 1-2.4-5.7"/><path d="M20 4.4v4.2h-4.2"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M4.5 6.8h15"/><path d="M9.2 6.8V5.2a1 1 0 0 1 1-1h3.6a1 1 0 0 1 1 1v1.6"/><path d="M6.4 6.8l.9 12.3a1.1 1.1 0 0 0 1.1 1h7.2a1.1 1.1 0 0 0 1.1-1l.9-12.3"/><path d="M10 10.8v5.4M14 10.8v5.4"/>',
    "check": '<path d="M5 12.6l4.4 4.4L19 7.4"/>',
    "warning": '<path d="M12 3.8 21 19.6H3z"/><path d="M12 9.6v4.4"/><circle cx="12" cy="16.6" r="0.4" fill="currentColor"/>',
    "shield": '<path d="M12 3.2 19 5.8v5.4c0 4.4-2.9 7.6-7 9.6-4.2-2-7-5.2-7-9.6V5.8z"/><path d="M8.8 12l2.2 2.2 4.2-4.4"/>',
    "sparkle": '<path d="M12 3.5l1.8 5.2 5.2 1.8-5.2 1.8L12 17.5l-1.8-5.2L5 10.5l5.2-1.8z"/><path d="M18.5 16.2l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>',
    "github": '<path d="M9 19.2c-4.2 1.3-4.2-2.2-6-2.6m12 5.2v-3.3c0-.9.1-1.4-.4-1.9 2.4-.3 4.9-1.2 4.9-5.3a4.2 4.2 0 0 0-1.1-2.9 3.9 3.9 0 0 0-.1-2.9s-.9-.3-3 1.1a10.4 10.4 0 0 0-5.5 0C7.7 4.8 6.8 5.1 6.8 5.1a3.9 3.9 0 0 0-.1 2.9 4.2 4.2 0 0 0-1.1 2.9c0 4.1 2.5 5 4.9 5.3-.4.4-.5.8-.5 1.6v3.5"/>',
    "play": '<path d="M7.4 4.8v14.4L19.4 12z" fill="currentColor" stroke="none"/>',
    "pause": '<rect x="6.4" y="4.8" width="4" height="14.4" rx="1.2" fill="currentColor" stroke="none"/><rect x="13.6" y="4.8" width="4" height="14.4" rx="1.2" fill="currentColor" stroke="none"/>',
    "reset": '<path d="M4.6 12a7.4 7.4 0 1 0 2.2-5.2"/><path d="M4.6 4.6v4.2h4.2"/>',
    "bell": '<path d="M6.2 16.4V11a5.8 5.8 0 0 1 11.6 0v5.4l1.6 1.8H4.6z"/><path d="M10 20a2.2 2.2 0 0 0 4 0"/>',
    "bolt": '<path d="M13 2.8 5.6 13.4h5.2L11 21.2l7.4-10.6h-5.2z"/>',
    "star": '<path d="M12 3.4l2.6 5.4 5.9.8-4.3 4.1 1 5.9L12 16.8l-5.2 2.8 1-5.9-4.3-4.1 5.9-.8z"/>',
    "info": '<circle cx="12" cy="12" r="8.4"/><path d="M12 11v5.2"/><circle cx="12" cy="7.8" r="0.5" fill="currentColor"/>',
    "folder": '<path d="M3.6 6.8a1.2 1.2 0 0 1 1.2-1.2h4l1.8 2h7.6a1.2 1.2 0 0 1 1.2 1.2v8.8a1.2 1.2 0 0 1-1.2 1.2H4.8a1.2 1.2 0 0 1-1.2-1.2z"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "minus": '<path d="M5 12h14"/>',
    "chevron": '<path d="M8.5 10l3.5 3.5L15.5 10"/>',
    "timer": '<circle cx="12" cy="13.4" r="7.2"/><path d="M12 9.6v3.8l2.4 1.6"/><path d="M9.6 3.4h4.8"/><path d="M12 3.4v2.8"/>',
    "hourglass": '<path d="M6.6 3.6h10.8M6.6 20.4h10.8"/><path d="M7.6 3.6v2.6c0 2.4 4.4 3.6 4.4 5.8s-4.4 3.4-4.4 5.8v2.6"/><path d="M16.4 3.6v2.6c0 2.4-4.4 3.6-4.4 5.8s4.4 3.4 4.4 5.8v2.6"/>',
    "rocket": '<path d="M12 3c3 1.6 4.6 4.6 4.6 8.2 0 2-.6 3.8-1.7 5.4H9.1c-1.1-1.6-1.7-3.4-1.7-5.4C7.4 7.6 9 4.6 12 3z"/><circle cx="12" cy="9.4" r="1.6"/><path d="M9.1 16.6 7 20l3.3-1.2M14.9 16.6 17 20l-3.3-1.2"/>',
    "cloud": '<path d="M7 18.4a4.2 4.2 0 0 1-.7-8.3 5.6 5.6 0 0 1 10.8-1.5 4.6 4.6 0 0 1-.9 9.1z"/>',
    "planet": '<circle cx="12" cy="12" r="6.4"/><ellipse cx="12" cy="12" rx="10.5" ry="3.6" transform="rotate(-22 12 12)"/>',
    "moon": '<path d="M19.4 14.6A7.8 7.8 0 1 1 9.4 4.6a6.4 6.4 0 0 0 10 10z"/>',
    "compass": '<circle cx="12" cy="12" r="8.4"/><path d="M14.9 9.1 13.4 13.4 9.1 14.9 10.6 10.6z"/>',
    "tomato": '<circle cx="12" cy="13.8" r="6.4"/><path d="M12 7.4c-1.2-1.6-2.8-2-4.2-1.4 0 1.4.8 2.4 2 3M12 7.4c1.2-1.6 2.8-2 4.2-1.4 0 1.4-.8 2.4-2 3"/>',
    "eye": '<path d="M2.8 12S6 5.8 12 5.8 21.2 12 21.2 12 18 18.2 12 18.2 2.8 12 2.8 12z"/><circle cx="12" cy="12" r="2.8"/>',
    # —— 补充：成就 / 桌宠 / 通用 ——
    "spark": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.4 2.4M15.6 15.6 18 18M18 6l-2.4 2.4M8.4 15.6 6 18"/><circle cx="12" cy="12" r="2.4"/>',
    "alarm": '<circle cx="12" cy="13.4" r="7.2"/><path d="M12 9.8v3.6l2.3 1.5"/><path d="M4.6 5.4 7.4 3.4M19.4 5.4l-2.8-2"/><path d="M6.8 19l-1.3 1.6M17.2 19l1.3 1.6"/>',
    "comet": '<circle cx="17" cy="7" r="3"/><path d="M14.6 9.4 4 20"/><path d="M10.4 9.6 5 15M15.2 14l-3.4 4.4"/>',
    "galaxy": '<path d="M12 12c0-3 2.5-5 5.2-4.4 3 .7 4.3 4 2.6 6.8-1.9 3.1-6.2 3.9-9.4 2.2-3.6-1.9-4.9-6.4-2.8-9.8"/><circle cx="12" cy="12" r="1.6"/>',
    "ring": '<circle cx="12" cy="14" r="6.4"/><path d="M8.6 8.6 12 4l3.4 4.6"/><path d="M9.6 8.8 12 11l2.4-2.2"/>',
    "pet": '<rect x="4" y="7" width="16" height="12" rx="4"/><circle cx="9.2" cy="13" r="1.3" fill="currentColor"/><circle cx="14.8" cy="13" r="1.3" fill="currentColor"/><path d="M12 4v3"/><circle cx="12" cy="3.4" r="1"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.8v2.2M12 19v2.2M2.8 12H5M19 12h2.2M5.5 5.5 7 7M17 17l1.5 1.5M18.5 5.5 17 7M7 17l-1.5 1.5"/>',
    "globe": '<circle cx="12" cy="12" r="8.4"/><path d="M3.8 12h16.4"/><path d="M12 3.6c2.4 2.4 3.4 5.2 3.4 8.4s-1 6-3.4 8.4c-2.4-2.4-3.4-5.2-3.4-8.4s1-6 3.4-8.4z"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.2 1.2"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.2-1.2"/>',
    "copy": '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V6a1.5 1.5 0 0 0-1.5-1.5H6A1.5 1.5 0 0 0 4.5 6v8a1.5 1.5 0 0 0 1.5 1.5h2.5"/>',
    "volume": '<path d="M4.5 9.5h3.2L12 5.6v12.8l-4.3-3.9H4.5z"/><path d="M15.4 9a4 4 0 0 1 0 6M17.8 6.6a7.6 7.6 0 0 1 0 10.8"/>',
    "lock": '<rect x="5" y="10.6" width="14" height="9.4" rx="2"/><path d="M8 10.6V8a4 4 0 0 1 8 0v2.6"/>',
    "sliders": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "download": '<path d="M12 4v11"/><path d="M7.6 10.8 12 15.2l4.4-4.4"/><path d="M4.8 19.4h14.4"/>',
}

_FILLED_LOGO = """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/>
    </linearGradient>
    <linearGradient id="g2" x1="1" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{c3}"/><stop offset="1" stop-color="{c1}"/>
    </linearGradient>
  </defs>
  <circle cx="32" cy="32" r="15" fill="url(#g)"/>
  <circle cx="26.5" cy="26.5" r="4.2" fill="#FFFFFF" fill-opacity="0.38"/>
  <ellipse cx="32" cy="32" rx="28" ry="10.5" fill="none" stroke="url(#g2)" stroke-width="3.6" transform="rotate(-24 32 32)"/>
  <circle cx="55.2" cy="16.4" r="3.4" fill="{c3}"/>
</svg>
"""


def _svg_text(body: str, color: str, stroke_width: float = 1.8) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{stroke_width}" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )


@lru_cache(maxsize=256)
def pixmap(name: str, color: str, size: int = 18, stroke_width: float = 1.8, dpr: float = 2.0) -> QPixmap:
    body = _STROKE.get(name, _STROKE["info"]).replace("currentColor", color)
    svg = _svg_text(body, color, stroke_width)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    renderer.render(p, QRectF(0, 0, size * dpr, size * dpr))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name: str, color: str, size: int = 18, stroke_width: float = 1.8) -> QIcon:
    return QIcon(pixmap(name, color, size, stroke_width))


@lru_cache(maxsize=64)
def logo_pixmap(size: int = 40, c1: str = "#5B6CF9", c2: str = "#8C94FF", c3: str = "#FF7AD9", dpr: float = 2.0) -> QPixmap:
    svg = _FILLED_LOGO.format(c1=c1, c2=c2, c3=c3)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    renderer.render(p, QRectF(0, 0, size * dpr, size * dpr))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def logo_icon(size: int = 48) -> QIcon:
    ic = QIcon()
    ic.addPixmap(logo_pixmap(size))
    return ic