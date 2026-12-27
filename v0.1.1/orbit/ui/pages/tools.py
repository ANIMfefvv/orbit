"""小工具页：番茄钟 / 秒表 / 倒计时 / 世界时钟 / 闹钟。"""
from __future__ import annotations

import datetime as _dt
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTime, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from ...core import config
from ...core.store import read_json, write_json
from .. import common, icons, sound, theme
from ..widgets import Card, ElidedLabel, Segmented, ToggleSwitch, UnitSpin, clear_layout, make_button


# ══════════════════════════ 环形进度显示 ══════════════════════════
class RingDisplay(QWidget):
    def __init__(self, size: int = 230, parent=None):
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)
        self.progress = 0.0
        self.time_text = "00:00"
        self.sub_text = ""

    def set(self, progress: float, time_text: str, sub_text: str = "") -> None:
        if (progress, time_text, sub_text) == (self.progress, self.time_text, self.sub_text):
            return
        self.progress = progress
        self.time_text = time_text
        self.sub_text = sub_text
        self.update()

    def paintEvent(self, _ev) -> None:
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = self.width()
        width = 9.0
        m = width / 2 + 3
        rect = QRectF(m, m, w - 2 * m, w - 2 * m)
        pen = QPen(QColor(c["border"]), width)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawEllipse(rect)
        prog = max(0.0, min(1.0, self.progress))
        if prog > 0.0005:
            g = theme.color("accent")
            pen2 = QPen(g, width)
            pen2.setCapStyle(Qt.RoundCap)
            p.setPen(pen2)
            p.drawArc(rect, 90 * 16, int(-prog * 360 * 16))
        # 中间时间
        f = QFont(self.font())
        f.setPointSizeF(28)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(c["text"]))
        p.drawText(rect, Qt.AlignCenter, self.time_text)
        if self.sub_text:
            f2 = QFont(self.font())
            f2.setPointSizeF(9.5)
            p.setFont(f2)
            p.setPen(QColor(c["text2"]))
            r2 = QRectF(rect.left(), rect.center().y() + rect.height() * 0.16, rect.width(), 24)
            p.drawText(r2, Qt.AlignHCenter | Qt.AlignTop, self.sub_text)
        p.end()


# ══════════════════════════ 番茄钟 ══════════════════════════
class PomodoroWidget(QWidget):
    MODES = [("focus", "专注 25 分", 25 * 60), ("short", "短休 5 分", 5 * 60), ("long", "长休 15 分", 15 * 60)]

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.mode_idx = 0
        self.remaining = float(self.MODES[0][2])
        self.running = False
        self._last = 0.0
        self._rounds = 0  # 连续完成的专注轮数（4 轮后建议长休）
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        lay.setAlignment(Qt.AlignHCenter)
        self.seg = Segmented([m[1] for m in self.MODES], current=0)
        self.seg.changed.connect(self._switch_mode)
        lay.addWidget(self.seg, 0, Qt.AlignHCenter)
        self.ring = RingDisplay(236)
        lay.addWidget(self.ring, 0, Qt.AlignHCenter)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.setAlignment(Qt.AlignHCenter)
        self.btn_toggle = make_button("开始专注", "play", cls="primary")
        self.btn_toggle.setMinimumWidth(120)
        self.btn_toggle.clicked.connect(self.toggle)
        btns.addWidget(self.btn_toggle)
        self.btn_reset = make_button("重置", "reset")
        self.btn_reset.clicked.connect(self.reset)
        btns.addWidget(self.btn_reset)
        lay.addLayout(btns)
        self.caption = QLabel("")
        self.caption.setProperty("class", "muted")
        self.caption.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.caption)
        self._refresh_ui()

    def _switch_mode(self, idx: int) -> None:
        self.mode_idx = idx
        self.running = False
        self.remaining = float(self.MODES[idx][2])
        self._refresh_ui()

    def toggle(self) -> None:
        if self.running:
            self.running = False
        else:
            if self.remaining <= 0:
                self.remaining = float(self.MODES[self.mode_idx][2])
            self.running = True
            self._last = time.monotonic()
        self._refresh_ui()

    def reset(self) -> None:
        self.running = False
        self.remaining = float(self.MODES[self.mode_idx][2])
        self._refresh_ui()

    def _finish(self) -> None:
        self.running = False
        mode = self.MODES[self.mode_idx][0]
        if mode == "focus":
            self.page.store["pomodoro_done"] = int(self.page.store.get("pomodoro_done") or 0) + 1
            self.page.save_store()
            self.page.manager.bump("pomodoro", 1)
            if 0 <= _dt.datetime.now().hour < 5:
                self.page.manager.bump("pomodoro_night", 1)
            self._rounds += 1
            self.page.window.notify("番茄钟完成", "做得好！起来活动一下，喝口水吧 ☕")
            sound.play("done")
            self.mode_idx = 2 if self._rounds % 4 == 0 else 1
        else:
            self.page.window.notify("休息结束", "准备好了就开始下一轮专注吧")
            sound.play("chime")
            self.mode_idx = 0
        self.remaining = float(self.MODES[self.mode_idx][2])
        self.seg.set_current(self.mode_idx)
        self._refresh_ui()

    def tick(self) -> None:
        if not self.running:
            return
        now = time.monotonic()
        dt = now - self._last
        self._last = now
        self.remaining -= dt
        if self.remaining <= 0:
            self.remaining = 0.0
            self._finish()
            return
        self._refresh_ui()

    def _refresh_ui(self) -> None:
        mode, _, total = self.MODES[self.mode_idx]
        prog = 1.0 - (self.remaining / total) if total else 0.0
        sub = {"focus": "专注中…" if self.running else "专注", "short": "短休息", "long": "长休息"}[mode]
        self.ring.set(prog, common.fmt_clock(self.remaining), sub)
        self.btn_toggle.setText("暂停" if self.running else ("开始专注" if mode == "focus" else "开始休息"))
        self.btn_toggle.setIcon(icons.icon("pause" if self.running else "play", "#FFFFFF", 16))
        done = int(self.page.store.get("pomodoro_done") or 0)
        total_done = int(self.page.manager.value("pomodoro"))
        self.caption.setText(f"今日完成 {done} 个 · 累计完成 {total_done} 个番茄钟")


# ══════════════════════════ 秒表 ══════════════════════════
class StopwatchWidget(QWidget):
    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.elapsed = 0.0
        self.running = False
        self._last = 0.0
        self.laps: list[float] = []
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        self.time_lbl = QLabel("00:00.00")
        self.time_lbl.setAlignment(Qt.AlignCenter)
        self.time_lbl.setStyleSheet(
            'font-family: "Segoe UI Variable Display", "Consolas", "SF Mono", monospace; font-size: 54px; font-weight: 600;'
        )
        lay.addWidget(self.time_lbl)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.setAlignment(Qt.AlignHCenter)
        self.btn_toggle = make_button("开始", "play", cls="primary")
        self.btn_toggle.setMinimumWidth(110)
        self.btn_toggle.clicked.connect(self.toggle)
        btns.addWidget(self.btn_toggle)
        self.btn_lap = make_button("计次", "plus")
        self.btn_lap.clicked.connect(self.lap)
        btns.addWidget(self.btn_lap)
        self.btn_reset = make_button("重置", "reset")
        self.btn_reset.clicked.connect(self.reset)
        btns.addWidget(self.btn_reset)
        lay.addLayout(btns)
        self.lap_list = QListWidget()
        self.lap_list.setMaximumHeight(190)
        self.lap_list.setStyleSheet("QListWidget { background: transparent; border: none; } QListWidget::item { padding: 7px 10px; border-bottom: 1px solid %s; }" % theme.colors()["border"])
        lay.addWidget(self.lap_list)
        self._refresh()

    def toggle(self) -> None:
        if self.running:
            self.running = False
        else:
            self.running = True
            self._last = time.monotonic()
        self._refresh()

    def reset(self) -> None:
        self.running = False
        self.elapsed = 0.0
        self.laps.clear()
        self.lap_list.clear()
        self._refresh()

    def lap(self) -> None:
        if not self.running:
            return
        self.laps.append(self.elapsed)
        self.page.manager.bump("laps", 1)
        self._refresh()

    @staticmethod
    def fmt(t: float) -> str:
        m, s = divmod(t, 60)
        h, m = divmod(int(m), 60)
        cs = int((t % 1.0) * 100)
        if h:
            return f"{h}:{m:02d}:{int(s):02d}.{cs:02d}"
        return f"{int(m):02d}:{int(s):02d}.{cs:02d}"

    def tick(self) -> None:
        if not self.running:
            return
        now = time.monotonic()
        self.elapsed += now - self._last
        self._last = now
        self._refresh()

    def _refresh(self) -> None:
        self.time_lbl.setText(self.fmt(self.elapsed))
        self.btn_toggle.setText("暂停" if self.running else "开始")
        self.btn_toggle.setIcon(icons.icon("pause" if self.running else "play", "#FFFFFF", 16))
        # 计次列表（最新在上）
        if self.lap_list.count() != len(self.laps):
            self.lap_list.clear()
            prev = 0.0
            for i, t in enumerate(self.laps):
                diff = t - prev
                prev = t
                self.lap_list.insertItem(0, f"第 {i + 1} 次    分段 {self.fmt(diff)}    总计 {self.fmt(t)}")
        elif self.laps:
            pass


# ══════════════════════════ 倒计时 ══════════════════════════
class CountdownWidget(QWidget):
    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.total = 300.0
        self.remaining = 300.0
        self.running = False
        self._last = 0.0
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        lay.setAlignment(Qt.AlignHCenter)
        self.ring = RingDisplay(236)
        lay.addWidget(self.ring, 0, Qt.AlignHCenter)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.setAlignment(Qt.AlignHCenter)
        self.spin_h = UnitSpin("时", width=46)
        self.spin_h.spin.setRange(0, 23)
        self.spin_m = UnitSpin("分", width=46)
        self.spin_m.spin.setRange(0, 59)
        self.spin_m.spin.setValue(5)
        self.spin_s = UnitSpin("秒", width=46)
        self.spin_s.spin.setRange(0, 59)
        for w in (self.spin_h, self.spin_m, self.spin_s):
            w.spin.setButtonSymbols(QSpinBox.NoButtons)
            w.spin.setAlignment(Qt.AlignCenter)
            w.spin.valueChanged.connect(self._spins_changed)
            row.addWidget(w)
        lay.addLayout(row)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.setAlignment(Qt.AlignHCenter)
        self.btn_toggle = make_button("开始", "play", cls="primary")
        self.btn_toggle.setMinimumWidth(110)
        self.btn_toggle.clicked.connect(self.toggle)
        btns.addWidget(self.btn_toggle)
        self.btn_reset = make_button("重置", "reset")
        self.btn_reset.clicked.connect(self.reset)
        btns.addWidget(self.btn_reset)
        lay.addLayout(btns)
        self._refresh()

    def _countdown_total(self) -> int:
        return self.spin_h.spin.value() * 3600 + self.spin_m.spin.value() * 60 + self.spin_s.spin.value()

    def _spins_changed(self, *_):
        if not self.running:
            t = self._countdown_total()
            self.total = float(max(1, t))
            self.remaining = self.total
            self._refresh()

    def toggle(self) -> None:
        if self.running:
            self.running = False
        else:
            t = self._countdown_total()
            if t <= 0:
                return
            if self.remaining <= 0 or abs(self.remaining - self.total) < 0.01:
                self.total = float(t)
                self.remaining = self.total
            if t >= 3600:
                self.page.manager.bump("countdown_long", 1)
            self.running = True
            self._last = time.monotonic()
        self._refresh()

    def reset(self) -> None:
        self.running = False
        t = self._countdown_total()
        self.total = float(max(1, t))
        self.remaining = self.total
        self._refresh()

    def tick(self) -> None:
        if not self.running:
            return
        now = time.monotonic()
        self.remaining -= now - self._last
        self._last = now
        if self.remaining <= 0:
            self.remaining = 0.0
            self.running = False
            self.page.manager.bump("countdown_done", 1)
            self.page.window.notify("倒计时结束", "时间到了！")
            sound.play("alarm")
        self._refresh()

    def _refresh(self) -> None:
        prog = 1.0 - (self.remaining / self.total) if self.total else 0.0
        sub = "倒计时中…" if self.running else ("时间到！" if self.remaining <= 0 else "准备就绪")
        if self.total >= 3600:
            txt = common.fmt_clock(self.remaining)
        else:
            s = int(round(self.remaining))
            txt = f"{s // 60:02d}:{s % 60:02d}"
        self.ring.set(prog, txt, sub)
        self.btn_toggle.setText("暂停" if self.running else "开始")
        self.btn_toggle.setIcon(icons.icon("pause" if self.running else "play", "#FFFFFF", 16))


# ══════════════════════════ 时钟 ══════════════════════════
class ClockWidget(QWidget):
    # (名称, IANA 时区, 兜底 UTC 偏移小时)
    WORLD = [
        ("北京", "Asia/Shanghai", 8),
        ("东京", "Asia/Tokyo", 9),
        ("伦敦", "Europe/London", 0),
        ("纽约", "America/New_York", -5),
        ("悉尼", "Australia/Sydney", 11),
    ]

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(6)
        lay.setAlignment(Qt.AlignHCenter)
        self.time_lbl = QLabel("00:00:00")
        self.time_lbl.setAlignment(Qt.AlignCenter)
        self.time_lbl.setStyleSheet(
            'font-family: "Segoe UI Variable Display", "SF Pro Display", "Segoe UI", sans-serif; font-size: 64px; font-weight: 600;'
        )
        lay.addWidget(self.time_lbl)
        self.date_lbl = QLabel("")
        self.date_lbl.setAlignment(Qt.AlignCenter)
        self.date_lbl.setProperty("class", "muted")
        lay.addWidget(self.date_lbl)
        lay.addSpacing(14)
        card = Card()
        card.setAttribute(Qt.WA_StyledBackground, True)
        gl = QHBoxLayout(card)
        gl.setContentsMargins(16, 12, 16, 12)
        gl.setSpacing(8)
        self.world_box = QHBoxLayout()
        self.world_box.setSpacing(8)
        gl.addLayout(self.world_box)
        lay.addWidget(card)
        lay.addStretch(1)
        self._world_labels = []
        for name, tz, off in self.WORLD:
            col = QVBoxLayout()
            col.setSpacing(0)
            nm = QLabel(name)
            nm.setAlignment(Qt.AlignCenter)
            nm.setProperty("class", "faint")
            tm = QLabel("--:--")
            tm.setAlignment(Qt.AlignCenter)
            tm.setStyleSheet("font-size: 18px; font-weight: 700;")
            col.addWidget(tm)
            col.addWidget(nm)
            self.world_box.addLayout(col, 1)
            self._world_labels.append((tz, off, tm))

    def tick(self) -> None:
        now = _dt.datetime.now()
        self.time_lbl.setText(now.strftime("%H:%M:%S"))
        week = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"][now.weekday()]
        self.date_lbl.setText(f"{now.year} 年 {now.month} 月 {now.day} 日 · {week}")
        for tz, off, lbl in self._world_labels:
            try:
                from zoneinfo import ZoneInfo

                t = _dt.datetime.now(ZoneInfo(tz))
            except Exception:
                # Windows 无系统时区库且未装 tzdata 时，退回固定 UTC 偏移
                t = _dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(hours=off)
            lbl.setText(t.strftime("%H:%M"))


# ══════════════════════════ 闹钟 ══════════════════════════
class AlarmDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新建闹钟")
        self.setFixedWidth(330)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        l1 = QLabel("时间")
        l1.setProperty("class", "cardTitle")
        lay.addWidget(l1)
        self.time_edit = QTimeEdit()
        self.time_edit.setDisplayFormat("HH:mm")
        self.time_edit.setTime(QTime.currentTime().addSecs(600))
        self.time_edit.setAlignment(Qt.AlignCenter)
        self.time_edit.setStyleSheet("font-size: 26px; font-weight: 700; padding: 8px;")
        lay.addWidget(self.time_edit)
        l2 = QLabel("备注")
        l2.setProperty("class", "cardTitle")
        lay.addWidget(l2)
        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("起床、开会、喝水…")
        lay.addWidget(self.label_edit)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = make_button("取消")
        cancel.clicked.connect(self.reject)
        ok = make_button("添加", cls="primary")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)


class AlarmWidget(QWidget):
    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self._fired: set[str] = set()
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        head = QHBoxLayout()
        self.summary = QLabel("到点会在桌面右下角提醒并响铃")
        self.summary.setProperty("class", "muted")
        head.addWidget(self.summary, 1)
        add = make_button("添加闹钟", "plus", cls="primary")
        add.clicked.connect(self.add_alarm)
        head.addWidget(add)
        lay.addLayout(head)
        self.list_box = QVBoxLayout()
        self.list_box.setSpacing(8)
        lay.addLayout(self.list_box)
        lay.addStretch(1)
        self.render()

    def alarms(self) -> list[dict]:
        return self.page.store.setdefault("alarms", [])

    def add_alarm(self) -> None:
        dlg = AlarmDialog(self)
        if dlg.exec() == QDialog.Accepted:
            t = dlg.time_edit.time().toString("HH:mm")
            label = dlg.label_edit.text().strip()
            self.alarms().append({"id": f"a{int(time.time() * 1000)}", "time": t, "label": label, "enabled": True})
            self.page.save_store()
            self.page.manager.bump("alarm_created", 1)
            self.render()

    def render(self) -> None:
        c = theme.colors()
        clear_layout(self.list_box)
        alarms = self.alarms()
        if not alarms:
            empty = Card()
            empty.setAttribute(Qt.WA_StyledBackground, True)
            el = QVBoxLayout(empty)
            el.setContentsMargins(18, 22, 18, 22)
            lab = QLabel("还没有闹钟，点右上角「添加闹钟」新建一个吧")
            lab.setProperty("class", "muted")
            lab.setAlignment(Qt.AlignCenter)
            el.addWidget(lab)
            self.list_box.addWidget(empty)
            return
        for a in sorted(alarms, key=lambda x: x.get("time", "")):
            card = Card()
            card.setAttribute(Qt.WA_StyledBackground, True)
            hl = QHBoxLayout(card)
            hl.setContentsMargins(18, 12, 14, 12)
            hl.setSpacing(12)
            tm = QLabel(a.get("time", "00:00"))
            tm.setStyleSheet("font-size: 26px; font-weight: 800;")
            hl.addWidget(tm)
            lb = ElidedLabel(a.get("label") or "闹钟", Qt.ElideRight)
            lb.setProperty("class", "muted")
            hl.addWidget(lb, 1)
            sw = ToggleSwitch(checked=bool(a.get("enabled", True)))
            sw.toggled.connect(lambda on, aid=a.get("id"): self._toggle(aid, on))
            hl.addWidget(sw)
            db = make_button("", "trash", cls="danger")
            db.clicked.connect(lambda _=False, aid=a.get("id"): self._delete(aid))
            hl.addWidget(db)
            self.list_box.addWidget(card)

    def _toggle(self, aid: str, on: bool) -> None:
        for a in self.alarms():
            if a.get("id") == aid:
                a["enabled"] = bool(on)
        self.page.save_store()

    def _delete(self, aid: str) -> None:
        self.page.store["alarms"] = [a for a in self.alarms() if a.get("id") != aid]
        self.page.save_store()
        self.render()

    def tick(self) -> None:
        now = _dt.datetime.now()
        key_now = now.strftime("%Y-%m-%d %H:%M")
        for a in list(self.alarms()):
            if not a.get("enabled", True):
                continue
            if a.get("time") == now.strftime("%H:%M"):
                fk = f"{key_now}|{a.get('id')}"
                if fk in self._fired:
                    continue
                self._fired.add(fk)
                if len(self._fired) > 64:
                    self._fired = set(list(self._fired)[-32:])
                self._ring(a)

    def _ring(self, a: dict) -> None:
        label = a.get("label") or "闹钟"
        self.page.window.notify(f"闹钟 · {a.get('time')}", label)
        for i in range(3):
            QTimer.singleShot(i * 900, lambda: sound.play("alarm"))


# ══════════════════════════ 工具页外壳 ══════════════════════════
class ToolsPage(QWidget):
    TABS = ["番茄钟", "秒表", "倒计时", "时钟", "闹钟"]
    TOOL_KEYS = ["pomodoro", "stopwatch", "countdown", "clock", "alarm"]

    def __init__(self, engine, window, manager, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.window = window
        self.manager = manager
        self.store = read_json(config.TOOLS_FILE, {})
        if not isinstance(self.store, dict):
            self.store = {}
        self.store.setdefault("alarms", [])
        self._last_day = _dt.date.today().isoformat()
        self._build()

    def save_store(self) -> None:
        write_json(config.TOOLS_FILE, self.store)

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
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 12, 28, 24)
        root.setSpacing(14)

        head = QHBoxLayout()
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        title = QLabel("小工具")
        title.setProperty("class", "pageTitle")
        sub = ElidedLabel("番茄钟 · 秒表 · 倒计时 · 时钟 · 闹钟 —— 轻量不臃肿，和加速器住在一起", Qt.ElideRight)
        sub.setProperty("class", "pageSub")
        tcol.addWidget(title)
        tcol.addWidget(sub)
        head.addLayout(tcol, 1)
        self.tabs = Segmented(self.TABS, current=0)
        self.tabs.changed.connect(self._switch)
        head.addWidget(self.tabs, 0, Qt.AlignBottom)
        root.addLayout(head)

        self.stack = QStackedWidget()
        self.pomodoro = PomodoroWidget(self)
        self.stopwatch = StopwatchWidget(self)
        self.countdown = CountdownWidget(self)
        self.clock = ClockWidget(self)
        self.alarm = AlarmWidget(self)
        for w in (self.pomodoro, self.stopwatch, self.countdown, self.clock, self.alarm):
            page_wrap = QWidget()
            wl = QVBoxLayout(page_wrap)
            wl.setContentsMargins(0, 6, 0, 0)
            wl.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
            wl.addWidget(w)
            self.stack.addWidget(page_wrap)
        root.addWidget(self.stack)
        root.addStretch(1)

    def show_tool(self, key: str) -> None:
        """切换到指定工具（供右键菜单「小工具」调用）。"""
        if key not in self.TOOL_KEYS:
            return
        idx = self.TOOL_KEYS.index(key)
        self.tabs.set_current(idx)
        self._switch(idx)
        if key == "alarm":
            self.alarm.render()

    def _switch(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)

    def tick(self) -> None:
        today = _dt.date.today().isoformat()
        if today != self._last_day:
            # 新的一天：番茄钟计数按天重置（累计数仍在成就指标里）
            self._last_day = today
            self.store["pomodoro_done"] = 0
            self.save_store()
            self.pomodoro._refresh_ui()
        self.pomodoro.tick()
        self.stopwatch.tick()
        self.countdown.tick()
        self.clock.tick()
        self.alarm.tick()