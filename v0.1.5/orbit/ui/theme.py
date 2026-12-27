"""Orbit 主题：macOS 系统设置风格 + 星蓝紫强调色，跟随系统深浅色。

设计要点：
  - 浅色：窗口 #F5F5F7 / 侧栏 #ECECF1 / 卡片 #FFFFFF，文字 #1D1D1F / #6E6E73
  - 深色：窗口 #15151B / 侧栏 #1B1B23 / 卡片 #23232D，文字 #F5F5F7 / #A1A1AA
  - 强调色：星蓝紫 #5B6CF9 → #8C94FF 渐变；成功 #30D158 / 警告 #FF9F0A / 危险 #FF453A
"""
from __future__ import annotations

import sys
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

LIGHT = {
    "window": "#F5F5F7",
    "window_alt": "#EDEDF2",
    "sidebar": "#ECECF1",
    "card": "#FFFFFF",
    "card_alt": "#F7F7FA",
    "input": "#FFFFFF",
    "border": "#E3E3EA",
    "border_strong": "#D2D2DC",
    "text": "#1D1D1F",
    "text2": "#6E6E73",
    "text3": "#98989F",
    "accent": "#5B6CF9",
    "accent2": "#8C94FF",
    "accent_soft": "rgba(91,108,249,0.12)",
    "accent_soft2": "rgba(91,108,249,0.20)",
    "success": "#28C76F",
    "warn": "#FF9F0A",
    "warn_soft": "rgba(255,159,10,0.12)",
    "danger": "#FF453A",
    "danger_soft": "rgba(255,69,58,0.12)",
    "shadow": "rgba(20,20,40,0.16)",
    "hover": "rgba(0,0,0,0.045)",
    "selected": "rgba(91,108,249,0.13)",
    "segment_bg": "rgba(120,120,128,0.12)",
}

DARK = {
    "window": "#15151B",
    "window_alt": "#1B1B23",
    "sidebar": "#1A1A22",
    "card": "#23232D",
    "card_alt": "#2A2A36",
    "input": "#1D1D26",
    "border": "#33333F",
    "border_strong": "#44445A",
    "text": "#F5F5F7",
    "text2": "#A1A1AA",
    "text3": "#71717A",
    "accent": "#6F7CFF",
    "accent2": "#9AA1FF",
    "accent_soft": "rgba(111,124,255,0.16)",
    "accent_soft2": "rgba(111,124,255,0.26)",
    "success": "#32D74B",
    "warn": "#FF9F0A",
    "warn_soft": "rgba(255,159,10,0.16)",
    "danger": "#FF453A",
    "danger_soft": "rgba(255,69,58,0.16)",
    "shadow": "rgba(0,0,0,0.45)",
    "hover": "rgba(255,255,255,0.06)",
    "selected": "rgba(111,124,255,0.20)",
    "segment_bg": "rgba(120,120,128,0.24)",
}

_current = "light"

# 动态属性选择器统一写成 [class="xxx"]（Qt 不支持 .xxx 匹配动态属性）
_QSS = Template(r"""
* {
    font-family: "Segoe UI Variable Text", "PingFang SC", "Microsoft YaHei UI", "Segoe UI", sans-serif;
    outline: none;
}
QWidget#root {
    background: $window;
    border: 1px solid $border;
    border-radius: 14px;
}
QWidget#root[maximized="true"] {
    border-radius: 0px;
    border: none;
}
QWidget { color: $text; font-size: 13px; }
QToolTip {
    background: $card; color: $text; border: 1px solid $border;
    padding: 6px 8px; border-radius: 6px;
}

/* ── 顶栏 / 侧栏 ── */
QWidget#titlebar, QWidget#sidebar { background: transparent; }
QLabel[class="appTitle"] { color: $text2; font-size: 12px; font-weight: 600; letter-spacing: 0.4px; }
QPushButton[class="navItem"] {
    text-align: left; border: none; border-radius: 9px;
    padding: 8px 12px; font-size: 13.5px; color: $text;
    background: transparent;
}
QPushButton[class="navItem"]:hover { background: $hover; }
QPushButton[class="navItem"]:checked { background: $selected; color: $accent; font-weight: 600; }
QLabel[class="sideVersion"] { color: $text3; font-size: 11px; }
QLabel[class="sideState"] { color: $text2; font-size: 12px; }

/* ── 文本 ── */
QLabel[class="pageTitle"] { font-size: 24px; font-weight: 700; color: $text; }
QLabel[class="pageSub"] { font-size: 12.5px; color: $text2; }
QLabel[class="cardTitle"] { font-size: 13px; font-weight: 600; color: $text2; }
QLabel[class="muted"] { color: $text2; }
QLabel[class="faint"] { color: $text3; }
QLabel[class="bigTime"] { font-size: 44px; font-weight: 700; color: $text; }

/* ── 卡片 ── */
QFrame[class="card"] {
    background: $card; border: 1px solid $border; border-radius: 14px;
}
QFrame[class="cardAlt"] {
    background: $card_alt; border: 1px solid $border; border-radius: 12px;
}
QFrame[class="heroCard"] {
    background: $card; border: 1px solid $border; border-radius: 18px;
}
QFrame[class="warnCard"] {
    background: $warn_soft; border: 1px solid rgba(255,159,10,0.35); border-radius: 12px;
}
QFrame[class="divider"] { background: $border; max-height: 1px; min-height: 1px; border: none; }

/* ── 按钮 ── */
QPushButton {
    border: 1px solid $border_strong; border-radius: 8px;
    padding: 6px 14px; background: $card; color: $text; font-size: 13px;
}
QPushButton:hover { background: $hover; }
QPushButton:pressed { background: $accent_soft; }
QPushButton:disabled { color: $text3; }
QPushButton[class="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 $accent, stop:1 $accent2);
    color: #FFFFFF; border: none; font-weight: 600; padding: 7px 16px;
}
QPushButton[class="primary"]:hover { background: $accent; }
QPushButton[class="primary"]:disabled { background: $border_strong; color: $text3; }
QPushButton[class="ghost"] {
    background: transparent; border: none; color: $accent; padding: 4px 8px;
}
QPushButton[class="ghost"]:hover { background: $accent_soft; }
QPushButton[class="danger"] { color: $danger; background: transparent; border: none; }
QPushButton[class="danger"]:hover { background: $danger_soft; }
QPushButton[class="segment"] {
    border: none; border-radius: 7px; padding: 5px 12px;
    background: transparent; color: $text; font-size: 12.5px;
}
QPushButton[class="segment"]:hover { background: $hover; }
QPushButton[class="segment"]:checked { background: $card; color: $text; font-weight: 600; border: 1px solid $border; }
QWidget#segmented { background: $segment_bg; border-radius: 9px; }

/* ── 输入控件 ── */
QLineEdit, QSpinBox, QTimeEdit, QComboBox, QDoubleSpinBox {
    background: $input; border: 1px solid $border_strong; border-radius: 8px;
    padding: 6px 10px; color: $text; selection-background-color: $accent;
    min-height: 18px;
}
QLineEdit:focus, QSpinBox:focus, QTimeEdit:focus, QComboBox:focus, QDoubleSpinBox:focus { border: 1.5px solid $accent; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: $card; color: $text; border: 1px solid $border; border-radius: 8px;
    selection-background-color: $accent_soft; selection-color: $text; outline: none;
}
QTimeEdit::up-button, QTimeEdit::down-button, QSpinBox::up-button, QSpinBox::down-button { width: 16px; border: none; background: transparent; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: $border_strong; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: $text3; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; }
QScrollBar::handle:horizontal { background: $border_strong; border-radius: 4px; }

QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px; border: 1.5px solid $border_strong; background: $input; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }

QMenu {
    background: $card; border: 1px solid $border; border-radius: 10px; padding: 5px;
}
QMenu::item { padding: 6px 22px 6px 12px; border-radius: 6px; color: $text; }
QMenu::item:selected { background: $accent_soft; }
QMenu::separator { height: 1px; background: $border; margin: 4px 6px; }

QDialog { background: $window; }
QListWidget { background: transparent; border: none; }
""")


_MENU_QSS = Template(r"""
QMenu {
    background-color: $card;
    border: 1px solid $border_strong;
    border-radius: 12px;
    padding: 6px;
    color: $text;
}
QMenu::item {
    padding: 7px 28px 7px 14px;
    margin: 1px 4px;
    border-radius: 7px;
    background: transparent;
    color: $text;
    font-size: 13px;
}
QMenu::item:selected { background: $accent_soft; color: $accent; }
QMenu::item:disabled { color: $text3; }
QMenu::separator { height: 1px; background: $border; margin: 5px 8px; }
QMenu::icon { padding-left: 8px; }
QMenu::right-arrow { width: 8px; height: 8px; }
""")


def style_menu(menu) -> None:
    """给 QMenu / 子菜单套上 macOS 风格的圆角卡片样式（半透明无边框窗口 + 圆角）。"""
    c = colors()
    try:
        menu.setWindowFlags(menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        menu.setAttribute(Qt.WA_TranslucentBackground, True)
        menu.setStyleSheet(_MENU_QSS.substitute(**c))
    except Exception:
        pass


def current_theme() -> str:
    return _current


def colors() -> dict:
    return DARK if _current == "dark" else LIGHT


def color(key: str) -> QColor:
    return QColor(colors()[key])


def system_is_dark() -> bool:
    try:
        app = QApplication.instance()
        if app is not None:
            try:
                hints = app.styleHints()
                if hasattr(hints, "colorScheme"):
                    scheme = hints.colorScheme()
                    if scheme == Qt.ColorScheme.Dark:
                        return True
                    if scheme == Qt.ColorScheme.Light:
                        return False
            except Exception:
                pass
        if sys.platform == "win32":
            import winreg

            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                    val, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
                    return int(val) == 0
            except OSError:
                return False
        return False
    except Exception:
        return False


def resolve_theme(pref: str) -> str:
    if pref == "dark":
        return "dark"
    if pref == "light":
        return "light"
    return "dark" if system_is_dark() else "light"


def app_font(size: float = 9.5) -> QFont:
    f = QFont()
    f.setFamilies(["Segoe UI Variable Text", "PingFang SC", "Microsoft YaHei UI", "Segoe UI", "Noto Sans CJK SC", "Inter"])
    f.setPointSizeF(size)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def apply_theme(app: QApplication, pref: str = "system") -> str:
    """应用主题（pref: system/light/dark），返回实际使用的 light/dark。"""
    global _current
    resolved = resolve_theme(pref)
    _current = resolved
    c = colors()
    app.setStyle("Fusion")
    app.setFont(app_font(9.5))
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(c["window"]))
    pal.setColor(QPalette.WindowText, QColor(c["text"]))
    pal.setColor(QPalette.Base, QColor(c["input"]))
    pal.setColor(QPalette.AlternateBase, QColor(c["card_alt"]))
    pal.setColor(QPalette.Text, QColor(c["text"]))
    pal.setColor(QPalette.Button, QColor(c["card"]))
    pal.setColor(QPalette.ButtonText, QColor(c["text"]))
    pal.setColor(QPalette.Highlight, QColor(c["accent"]))
    pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ToolTipBase, QColor(c["card"]))
    pal.setColor(QPalette.ToolTipText, QColor(c["text"]))
    pal.setColor(QPalette.PlaceholderText, QColor(c["text3"]))
    app.setPalette(pal)
    app.setStyleSheet(_QSS.substitute(**c))
    return resolved


def repolish(widget) -> None:
    """主题切换后刷新单个控件（属性选择器依赖 polish）。"""
    try:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()
    except Exception:
        pass