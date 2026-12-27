"""成就页：徽章墙（数据驱动，自 orbit.core.achievements）。"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .. import common, icons, theme
from ..widgets import Card, clear_layout


class AchievementCard(QFrame):
    def __init__(self, item: dict, parent=None):
        super().__init__(parent)
        c = theme.colors()
        self.item = item
        unlocked = item.get("unlocked")
        self.setStyleSheet(
            f"AchievementCard {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 14px; }}"
        )
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 16, 14, 14)
        lay.setSpacing(6)
        lay.setAlignment(Qt.AlignHCenter)

        badge = QLabel()
        badge.setAlignment(Qt.AlignCenter)
        badge.setPixmap(common.badge_pixmap(item.get("icon", "star"), item.get("tier", "bronze"), 62, locked=not unlocked))
        badge.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(badge)

        name = QLabel(item.get("name", ""))
        name.setAlignment(Qt.AlignCenter)
        name.setStyleSheet(
            f"font-size: 13px; font-weight: 700; color: {c['text'] if unlocked else c['text2']}; background: transparent; border: none;"
        )
        lay.addWidget(name)

        tier_text = ("隐藏徽章" if item.get("hidden") else f"{item.get('tier_label', '')}徽章") + (" · 已解锁" if unlocked else " · 未解锁")
        tier = QLabel(tier_text)
        tier.setAlignment(Qt.AlignCenter)
        if unlocked and item.get("hidden"):
            tcol = c["accent"]
        elif unlocked:
            tcol = common.TIER_COLORS.get(item.get("tier", "bronze"), ("#999", "#bbb"))[0]
        else:
            tcol = c["text3"]
        tier.setStyleSheet(f"font-size: 11px; color: {tcol}; background: transparent; border: none;")
        lay.addWidget(tier)

        desc = QLabel(item.get("desc", ""))
        desc.setAlignment(Qt.AlignCenter)
        desc.setWordWrap(True)
        desc.setStyleSheet(f"font-size: 11.5px; color: {c['text2']}; background: transparent; border: none;")
        lay.addWidget(desc)

        if not unlocked:
            bar = QFrame()
            bar.setFixedHeight(5)
            bar.setStyleSheet(f"background: {c['border']}; border-radius: 2px; border: none;")
            prog = float(item.get("progress", 0) or 0)
            inner = QFrame(bar)
            inner.setFixedHeight(5)
            inner.setFixedWidth(max(2, int(140 * prog)))
            inner.setStyleSheet(
                f"background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {c['accent']}, stop:1 {c['accent2']}); border-radius: 2px; border: none;"
            )
            lay.addWidget(bar)
            pr = QLabel(common.fmt_progress_goal(item))
            pr.setAlignment(Qt.AlignCenter)
            pr.setStyleSheet(f"font-size: 11px; color: {c['text3']}; background: transparent; border: none;")
            lay.addWidget(pr)
        else:
            ts = item.get("unlocked_at") or 0
            when = time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else ""
            got = QLabel(f"解锁于 {when}")
            got.setAlignment(Qt.AlignCenter)
            got.setStyleSheet(f"font-size: 11px; color: {c['success']}; background: transparent; border: none;")
            lay.addWidget(got)
        self.setFixedHeight(206)


class AchievementsPage(QWidget):
    def __init__(self, engine, window, manager, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.window = window
        self.manager = manager
        self._fp = None
        self._build()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        self.root = QVBoxLayout(content)
        self.root.setContentsMargins(28, 12, 28, 24)
        self.root.setSpacing(14)

        head = QHBoxLayout()
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        title = QLabel("成就")
        title.setProperty("class", "pageTitle")
        self.sub = QLabel("加速、专注、和星灵互动都会解锁徽章 —— 还有一些隐藏成就等着被发现")
        self.sub.setProperty("class", "pageSub")
        tcol.addWidget(title)
        tcol.addWidget(self.sub)
        head.addLayout(tcol, 1)
        # 只显示已解锁数量，不显示总数
        self.count_lbl = QLabel("已解锁 0 项")
        self.count_lbl.setStyleSheet(f"font-size: 20px; font-weight: 800; color: {theme.colors()['accent']};")
        head.addWidget(self.count_lbl, 0, Qt.AlignBottom)
        self.root.addLayout(head)

        # 提示卡片（不展示总数 / 百分比）
        c = theme.colors()
        hint_card = Card()
        hint_card.setAttribute(Qt.WA_StyledBackground, True)
        hl = QHBoxLayout(hint_card)
        hl.setContentsMargins(18, 12, 18, 12)
        hl.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(icons.pixmap("trophy", c["accent"], 17))
        ic.setStyleSheet("background: transparent;")
        hl.addWidget(ic, 0, Qt.AlignVCenter)
        hint = QLabel("已解锁的徽章会亮起来；还有一些隐藏徽章不会提前显示，达成条件后会自动现身。")
        hint.setProperty("class", "muted")
        hint.setWordWrap(True)
        hl.addWidget(hint, 1)
        self.root.addWidget(hint_card)

        # 徽章墙
        self.grid_box = QGridLayout()
        self.grid_box.setHorizontalSpacing(12)
        self.grid_box.setVerticalSpacing(12)
        for i in range(4):
            self.grid_box.setColumnStretch(i, 1)
        self.root.addLayout(self.grid_box)
        self.root.addStretch(1)

    def tick(self, snap: dict | None = None) -> None:
        state = self.manager.state()
        fp = (state["unlocked"], tuple((i["id"], i.get("hidden"), round(i["progress"], 2)) for i in state["items"]))
        if fp == self._fp:
            return
        self._fp = fp
        done = state["unlocked"]
        self.count_lbl.setText(f"已解锁 {done} 项")

        clear_layout(self.grid_box)
        items = state["items"]
        # 已解锁在前、未解锁在后；同组保持数据定义顺序（由易到难）
        ordered = sorted(enumerate(items), key=lambda t: (0 if t[1]["unlocked"] else 1, t[0]))
        cols = 4
        for idx, (_orig, item) in enumerate(ordered):
            card = AchievementCard(item)
            self.grid_box.addWidget(card, idx // cols, idx % cols)