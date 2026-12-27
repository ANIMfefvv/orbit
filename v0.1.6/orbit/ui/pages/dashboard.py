"""首页：大圆形加速按钮 + 本次/累计用量 + 当前线路概览。"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from .. import common, theme
from ..widgets import Card, ElidedLabel, HLine, PowerButton, StatBlock, make_button

MODE_LABELS = {
    "auto": "自动选择",
    "hosts": "hosts 模式",
    "dns": "DNS 模式",
    "pac": "PAC 模式",
    "system": "系统代理",
    "proxy": "本机正向代理",
}


class DashboardPage(QWidget):
    def __init__(self, engine, window, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.window = window
        self._base_usage: dict | None = None
        self._was_running = False
        self._build()

    # ───────── UI 构建 ─────────
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        scroll.setWidget(content)
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 12, 28, 24)
        root.setSpacing(16)

        # 页头
        head = QHBoxLayout()
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        title = QLabel("首页")
        title.setProperty("class", "pageTitle")
        self.subtitle = ElidedLabel("Orbit 轨道 · 让 GitHub 一路畅通")
        self.subtitle.setProperty("class", "pageSub")
        tcol.addWidget(title)
        tcol.addWidget(self.subtitle)
        head.addLayout(tcol, 1)
        root.addLayout(head)

        # 证书提示条（未信任根证书时出现）
        self.cert_banner = QFrame()
        self.cert_banner.setStyleSheet(
            f"QFrame {{ background: {theme.colors()['warn_soft']}; border: 1px solid rgba(255,159,10,0.35); border-radius: 12px; }}"
        )
        bl = QHBoxLayout(self.cert_banner)
        bl.setContentsMargins(14, 10, 12, 10)
        bl.setSpacing(10)
        warn_ico = QLabel()
        from .. import icons

        warn_ico.setPixmap(icons.pixmap("warning", theme.colors()["warn"], 18))
        bl.addWidget(warn_ico, 0, Qt.AlignTop)
        self.cert_text = QLabel("")
        self.cert_text.setWordWrap(True)
        self.cert_text.setStyleSheet(f"color: {theme.colors()['text']}; font-size: 12.5px;")
        bl.addWidget(self.cert_text, 1)
        b1 = make_button("安装根证书", cls="ghost")
        b1.clicked.connect(lambda: self.window.install_certificate())
        bl.addWidget(b1)
        b2 = make_button("查看详情", cls="ghost")
        b2.clicked.connect(lambda: self.window.set_page(4))
        bl.addWidget(b2)
        self.cert_banner.setVisible(False)
        root.addWidget(self.cert_banner)

        # ── 主卡片 ──
        hero = Card(cls="heroCard")
        hero.setAttribute(Qt.WA_StyledBackground, True)
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(26, 22, 26, 22)
        hl.setSpacing(24)

        # 左：加速按钮
        left = QVBoxLayout()
        left.setSpacing(4)
        left.setAlignment(Qt.AlignHCenter)
        self.power = PowerButton(size=164)
        self.power.clicked.connect(self.window.toggle_accel)
        left.addWidget(self.power, 0, Qt.AlignHCenter)
        self.state_lbl = QLabel("未加速")
        self.state_lbl.setStyleSheet("font-size: 17px; font-weight: 600;")
        self.state_lbl.setAlignment(Qt.AlignCenter)
        left.addWidget(self.state_lbl)
        self.state_sub = ElidedLabel("点击圆形按钮启动 · 默认自动选择最佳模式")
        self.state_sub.setProperty("class", "muted")
        self.state_sub.setAlignment(Qt.AlignCenter)
        left.addWidget(self.state_sub)
        hl.addLayout(left, 0)

        # 右：本次统计 + 当前线路
        right = QVBoxLayout()
        right.setSpacing(12)

        cap = QLabel("本次运行")
        cap.setProperty("class", "cardTitle")
        right.addWidget(cap)

        stats = QHBoxLayout()
        stats.setSpacing(18)
        self.st_uptime = StatBlock("运行时长", "—")
        self.st_req = StatBlock("请求", "0")
        self.st_down = StatBlock("下载", "0 B")
        self.st_up = StatBlock("上传", "0 B")
        for w in (self.st_uptime, self.st_req, self.st_down, self.st_up):
            stats.addWidget(w, 1)
        right.addLayout(stats)

        right.addWidget(HLine())

        line_row = QHBoxLayout()
        line_row.setSpacing(10)
        self.line_dot = QLabel("●")
        self.line_dot.setStyleSheet(f"color: {theme.colors()['text3']}; font-size: 12px;")
        line_row.addWidget(self.line_dot)
        lcol = QVBoxLayout()
        lcol.setSpacing(1)
        self.line_lbl = ElidedLabel("尚未选择线路")
        self.line_lbl.setStyleSheet("font-size: 13.5px; font-weight: 600;")
        self.line_sub = ElidedLabel("启动后会自动发现 GitHub CDN 节点并测速")
        self.line_sub.setProperty("class", "muted")
        lcol.addWidget(self.line_lbl)
        lcol.addWidget(self.line_sub)
        line_row.addLayout(lcol, 1)
        self.ms_chip = QLabel("")
        self.ms_chip.setStyleSheet(
            f"background: {theme.colors()['accent_soft']}; color: {theme.colors()['accent']}; "
            "border-radius: 9px; padding: 3px 10px; font-weight: 700; font-size: 12px;"
        )
        self.ms_chip.setVisible(False)
        line_row.addWidget(self.ms_chip, 0, Qt.AlignVCenter)
        self.refresh_btn = make_button("刷新线路", cls="ghost")
        self.refresh_btn.clicked.connect(self.window.refresh_lines)
        line_row.addWidget(self.refresh_btn, 0, Qt.AlignVCenter)
        right.addLayout(line_row)
        right.addStretch(1)

        hl.addLayout(right, 1)
        root.addWidget(hero)

        # ── 底部两栏 ──
        bottom = QHBoxLayout()
        bottom.setSpacing(16)

        # 累计用量卡
        card = Card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(22, 18, 22, 18)
        cl.setSpacing(12)
        t = QLabel("累计用量")
        t.setProperty("class", "cardTitle")
        cl.addWidget(t)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(12)
        self.cum_req = StatBlock("累计请求", "0")
        self.cum_down = StatBlock("累计下载", "0 B")
        self.cum_up = StatBlock("累计上传", "0 B")
        self.cum_time = StatBlock("累计加速", "0 秒")
        # 2×2 排布：半宽卡片里 4 列会让「10 分 1 秒」这类长数值被省略，2 列两行更从容
        for i, w in enumerate((self.cum_req, self.cum_down, self.cum_up, self.cum_time)):
            grid.addWidget(w, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        cl.addLayout(grid)
        cl.addStretch(1)
        bottom.addWidget(card, 1)

        # 线路 Top 3
        card2 = Card()
        cl2 = QVBoxLayout(card2)
        cl2.setContentsMargins(22, 18, 22, 18)
        cl2.setSpacing(10)
        head2 = QHBoxLayout()
        t2 = QLabel("线路 Top 3")
        t2.setProperty("class", "cardTitle")
        head2.addWidget(t2)
        head2.addStretch(1)
        more = make_button("管理线路", cls="ghost")
        more.clicked.connect(lambda: self.window.set_page(1))
        head2.addWidget(more)
        cl2.addLayout(head2)
        self.top3_box = QVBoxLayout()
        self.top3_box.setSpacing(8)
        cl2.addLayout(self.top3_box)
        cl2.addStretch(1)
        bottom.addWidget(card2, 1)
        root.addLayout(bottom)
        root.addStretch(1)

    # ───────── 刷新 ─────────
    def tick(self, snap: dict) -> None:
        state = snap.get("state", "stopped")
        self.power.set_state(state)
        mode_label = snap.get("mode_label") or MODE_LABELS.get(snap.get("mode", ""), "")
        running = state == "running"
        if running:
            if not self._was_running or self._base_usage is None:
                u = snap.get("usage") or {}
                self._base_usage = {
                    "requests": u.get("requests", 0),
                    "bytes_up": u.get("bytes_up", 0),
                    "bytes_down": u.get("bytes_down", 0),
                }
            self.state_lbl.setText("加速中")
            self.state_sub.setText(f"{mode_label} · 点击停止")
        elif state == "starting":
            self.state_lbl.setText("正在启动…")
            self.state_sub.setText("正在发现线路并写入系统设置")
        elif state == "stopping":
            self.state_lbl.setText("正在停止…")
            self.state_sub.setText("正在还原系统设置")
        elif state == "error":
            self.state_lbl.setText("启动失败")
            err = snap.get("error") or ""
            self.state_sub.setText((err[:70] + "…") if len(err) > 70 else (err or "请查看日志"))
        else:
            self.state_lbl.setText("未加速")
            self.state_sub.setText("点击圆形按钮启动 · 默认自动选择最佳模式")
            self._base_usage = None
        self._was_running = running

        u = snap.get("usage") or {}
        base = self._base_usage or {"requests": 0, "bytes_up": 0, "bytes_down": 0}
        cur_req = max(0, int(u.get("requests", 0)) - int(base["requests"]))
        cur_down = max(0, int(u.get("bytes_down", 0)) - int(base["bytes_down"]))
        cur_up = max(0, int(u.get("bytes_up", 0)) - int(base["bytes_up"]))
        if running:
            self.st_uptime.set_value(common.fmt_clock(snap.get("uptime", 0)))
            self.st_req.set_value(f"{cur_req:,}")
            self.st_down.set_value(common.fmt_bytes(cur_down))
            self.st_up.set_value(common.fmt_bytes(cur_up))
        else:
            for w in (self.st_uptime, self.st_req, self.st_down, self.st_up):
                w.set_value("—" if state == "stopped" else w.value_lbl.text())

        self.cum_req.set_value(f"{int(u.get('requests', 0)):,}")
        self.cum_down.set_value(common.fmt_bytes(u.get("bytes_down", 0)))
        self.cum_up.set_value(common.fmt_bytes(u.get("bytes_up", 0)))
        secs = float(u.get("seconds", 0) or 0)
        self.cum_time.set_value(common.fmt_duration(secs) if secs >= 60 else f"{int(secs)} 秒")

        # 当前线路
        active = snap.get("active_line") or ""
        fb = snap.get("fallback_line") or ""
        using_fb = bool(snap.get("using_fallback"))
        ms = snap.get("active_ms") if active else snap.get("fallback_ms")
        if active:
            self.line_lbl.setText(active)
            if running:
                self.line_dot.setStyleSheet(f"color: {theme.colors()['success']}; font-size: 12px;")
                self.line_sub.setText(f"当前使用 · {mode_label}")
            else:
                self.line_dot.setStyleSheet(f"color: {theme.colors()['text3']}; font-size: 12px;")
                self.line_sub.setText(f"已测速 · 最优线路 · {mode_label or '未启动'}")
            if ms is not None:
                self.ms_chip.setText(f"{ms:.0f} ms")
                self.ms_chip.setVisible(True)
            else:
                self.ms_chip.setVisible(False)
        elif fb and using_fb:
            # v0.1.6：没有 ≤上限 的达标线路，但仍在使用「备选线路」（较慢但活着），避免误以为完全没在加速
            limit = snap.get("max_latency_ms", 150) or 150
            self.line_lbl.setText(fb)
            self.line_dot.setStyleSheet(f"color: {theme.colors()['warn']}; font-size: 12px;")
            if running:
                self.line_sub.setText(f"暂无 ≤{limit:.0f} ms 达标线路 · 正在使用较慢的备选线路")
            else:
                self.line_sub.setText(f"暂无 ≤{limit:.0f} ms 达标线路 · 启动后将使用该备选线路")
            if ms is not None:
                self.ms_chip.setText(f"{ms:.0f} ms")
                self.ms_chip.setVisible(True)
            else:
                self.ms_chip.setVisible(False)
        else:
            all_lines = snap.get("lines") or []
            limit = snap.get("max_latency_ms", 150) or 150
            if all_lines and snap.get("lines_last_refresh"):
                self.line_lbl.setText(f"暂无 ≤{limit:.0f} ms 的达标线路")
                self.line_sub.setText("已自动加快重测；可在「设置」里调整延迟上限")
                self.line_dot.setStyleSheet(f"color: {theme.colors()['warn']}; font-size: 12px;")
            else:
                self.line_lbl.setText("尚未选择线路")
                self.line_sub.setText("启动后会自动发现 GitHub CDN 节点并测速")
                self.line_dot.setStyleSheet(f"color: {theme.colors()['text3']}; font-size: 12px;")
            self.ms_chip.setVisible(False)

        # 证书提示
        trusted = bool(snap.get("ca_trusted"))
        self.cert_banner.setVisible(not trusted)
        if not trusted:
            self.cert_text.setText(
                "根证书尚未安装到系统：当前以「隧道透传」方式加速（不解密 HTTPS，已可正常访问 GitHub）。"
                "安装根证书后可启用 MITM 完整加速与 hosts / DNS 模式。"
            )

        # Top3
        self._render_top3(snap.get("lines") or [])

    def _render_top3(self, lines: list[dict]) -> None:
        from ..widgets import clear_layout

        ranked = [l for l in lines if l.get("enabled", True)]
        ranked.sort(key=lambda l: (bool(l.get("usable")), l.get("status") != "不可用", l.get("score", 0)), reverse=True)
        top = ranked[:3]
        # 只在内容变化时重建，避免每秒闪烁
        fp = tuple((l.get("id"), l.get("name"), l.get("address"), l.get("ms"), l.get("tls_ok"), l.get("status"), l.get("usable"), l.get("slow")) for l in top)
        if fp == getattr(self, "_top3_fp", None):
            return
        self._top3_fp = fp
        clear_layout(self.top3_box)
        if not top:
            empty = QLabel("还没有线路数据，点击左侧「刷新线路」试试")
            empty.setProperty("class", "muted")
            self.top3_box.addWidget(empty)
            return
        for i, l in enumerate(top):
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 2, 0, 2)
            rl.setSpacing(10)
            idx = QLabel(str(i + 1))
            idx.setFixedSize(22, 22)
            idx.setAlignment(Qt.AlignCenter)
            accent = theme.colors()["accent"] if i == 0 else theme.colors()["text2"]
            bg = theme.colors()["accent_soft"] if i == 0 else theme.colors()["hover"]
            idx.setStyleSheet(f"background: {bg}; color: {accent}; border-radius: 11px; font-weight: 700; font-size: 11px;")
            rl.addWidget(idx)
            col = QVBoxLayout()
            col.setSpacing(0)
            nm = ElidedLabel(l.get("name", ""), Qt.ElideRight)
            nm.setStyleSheet("font-size: 13px; font-weight: 600;")
            addr = ElidedLabel(l.get("address", ""), Qt.ElideRight)
            addr.setProperty("class", "faint")
            col.addWidget(nm)
            col.addWidget(addr)
            rl.addLayout(col, 1)
            ms = l.get("ms")
            st = QLabel(f"{ms:.0f} ms" if isinstance(ms, (int, float)) else l.get("status", "未测速"))
            if l.get("usable"):
                col2 = theme.colors()["success"]
            elif l.get("slow"):
                col2 = theme.colors()["warn"]
                st.setToolTip("超过延迟上限，不参与自动加速")
            else:
                col2 = theme.colors()["text3"]
            st.setStyleSheet(f"color: {col2}; font-weight: 700; font-size: 12.5px;")
            rl.addWidget(st)
            self.top3_box.addWidget(row)