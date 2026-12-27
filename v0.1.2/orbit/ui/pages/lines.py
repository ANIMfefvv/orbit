"""线路页：自动 CDN 线路 + 自定义线路，测速结果与启停。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import common, icons, theme
from ..widgets import Card, ElidedLabel, ToggleSwitch, clear_layout, make_button

KIND_LABEL = {"ip": "CDN IP", "domain": "域名", "socks": "SOCKS5", "http": "HTTP 代理"}
KIND_ICON = {"ip": "bolt", "domain": "route", "socks": "shield", "http": "cloud"}


class AddLineDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("添加自定义线路")
        self.setModal(True)
        self.setFixedWidth(400)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)

        def field(label: str):
            l = QLabel(label)
            l.setProperty("class", "cardTitle")
            lay.addWidget(l)

        field("线路类型")
        self.kind = QComboBox()
        for k in ("ip", "domain", "socks", "http"):
            self.kind.addItem(KIND_LABEL[k], k)
        lay.addWidget(self.kind)
        field("地址（IP 或域名）")
        self.host = QLineEdit()
        self.host.setPlaceholderText("例如 20.205.243.166 / example.com")
        lay.addWidget(self.host)
        field("端口")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(443)
        lay.addWidget(self.port)
        field("名称（可选）")
        self.name = QLineEdit()
        self.name.setPlaceholderText("不填则使用地址作为名称")
        lay.addWidget(self.name)
        field("备注（可选）")
        self.note = QLineEdit()
        lay.addWidget(self.note)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = make_button("取消")
        cancel.clicked.connect(self.reject)
        ok = make_button("添加", cls="primary")
        ok.clicked.connect(self._accept)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay.addSpacing(4)
        lay.addLayout(btns)
        self.kind.currentIndexChanged.connect(self._kind_changed)

    def _kind_changed(self, _idx: int) -> None:
        k = self.kind.currentData()
        self.port.setValue(443 if k in ("ip", "domain") else (1080 if k == "socks" else 8080))

    def _accept(self) -> None:
        if not self.host.text().strip():
            self.host.setFocus()
            return
        self.accept()

    def values(self) -> dict:
        return {
            "name": self.name.text().strip(),
            "kind": self.kind.currentData(),
            "host": self.host.text().strip(),
            "port": int(self.port.value()),
            "note": self.note.text().strip(),
        }


class LinesPage(QWidget):
    def __init__(self, engine, window, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.window = window
        self._building = False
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
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 12, 28, 24)
        root.setSpacing(14)

        head = QHBoxLayout()
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        title = QLabel("线路")
        title.setProperty("class", "pageTitle")
        self.sub = ElidedLabel("自动发现 GitHub CDN 节点并按 TCP+TLS 延迟打分，只选用延迟达标的最优线路", Qt.ElideRight)
        self.sub.setProperty("class", "pageSub")
        tcol.addWidget(title)
        tcol.addWidget(self.sub)
        head.addLayout(tcol, 1)
        self.refresh_btn = make_button("立即测速", "refresh")
        self.refresh_btn.clicked.connect(self.window.refresh_lines)
        head.addWidget(self.refresh_btn, 0, Qt.AlignBottom)
        add_btn = make_button("添加线路", "plus", cls="primary")
        add_btn.clicked.connect(self.open_add_dialog)
        head.addWidget(add_btn, 0, Qt.AlignBottom)
        root.addLayout(head)

        self.summary = QLabel("")
        self.summary.setProperty("class", "muted")
        root.addWidget(self.summary)

        self.list_box = QVBoxLayout()
        self.list_box.setSpacing(10)
        root.addLayout(self.list_box)
        root.addStretch(1)

    def open_add_dialog(self) -> None:
        dlg = AddLineDialog(self)
        if dlg.exec() == QDialog.Accepted:
            v = dlg.values()
            self.window.run_bg(lambda: self.engine.add_line(v["name"], v["kind"], v["host"], v["port"], v["note"]), after=self.window.request_snapshot)

    def _confirm_delete(self, line_id: str, name: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(self)
        box.setWindowTitle("删除线路")
        box.setText(f"确定删除自定义线路「{name}」吗？")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("删除")
        box.button(QMessageBox.Cancel).setText("取消")
        if box.exec() == QMessageBox.Yes:
            self.engine.remove_line(line_id)
            self.window.request_snapshot()

    def tick(self, snap: dict) -> None:
        lines = snap.get("lines") or []
        enabled = [l for l in lines if l.get("enabled", True)]
        limit = snap.get("max_latency_ms", 150) or 150
        usable = [l for l in enabled if l.get("usable")]
        slow = [l for l in enabled if l.get("slow")]
        last = snap.get("lines_last_refresh") or 0
        import time as _t

        when = _t.strftime("%H:%M:%S", _t.localtime(last)) if last else "尚未测速"
        tail = f"，其中 {len(slow)} 条过慢" if slow else ""
        self.summary.setText(f"共 {len(lines)} 条线路，启用 {len(enabled)} 条，达标（≤{limit:.0f} ms）{len(usable)} 条{tail} · 上次测速 {when}")

        active_id = snap.get("active_line_id") or ""
        st = snap.get("state") or ""
        # 仅在线路数据变化时重建列表（用简单指纹避免每秒重绘）
        fp = tuple((l.get("id"), l.get("enabled"), l.get("status"), l.get("ms"), l.get("name"), l.get("note"), l.get("cooldown"), l.get("usable"), l.get("slow")) for l in lines) + (active_id, st, limit)
        if fp == getattr(self, "_fp", None):
            return
        self._fp = fp

        clear_layout(self.list_box)
        if not lines:
            empty = Card()
            el = QVBoxLayout(empty)
            el.setContentsMargins(22, 26, 22, 26)
            lab = QLabel("还没有线路。启动一次加速后会自动发现；也可以点右上角「添加线路」手动加一条。")
            lab.setProperty("class", "muted")
            lab.setWordWrap(True)
            lab.setAlignment(Qt.AlignCenter)
            el.addWidget(lab)
            self.list_box.addWidget(empty)
            return

        ranked = sorted(lines, key=lambda l: (bool(l.get("usable")), float(l.get("score", 0) or 0)), reverse=True)
        for l in ranked:
            self.list_box.addWidget(self._make_row(l, snap))

    def _make_row(self, l: dict, snap: dict) -> QWidget:
        c = theme.colors()
        card = Card()
        card.setAttribute(Qt.WA_StyledBackground, True)
        hl = QHBoxLayout(card)
        hl.setContentsMargins(16, 12, 14, 12)
        hl.setSpacing(12)

        kind = l.get("kind", "ip")
        ic = QLabel()
        ic.setFixedSize(36, 36)
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(icons.pixmap(KIND_ICON.get(kind, "bolt"), c["accent"], 18))
        ic.setStyleSheet(f"background: {c['accent_soft']}; border-radius: 10px;")
        hl.addWidget(ic)

        col = QVBoxLayout()
        col.setSpacing(1)
        nm_row = QHBoxLayout()
        nm_row.setSpacing(6)
        nm = ElidedLabel(l.get("name", ""), Qt.ElideMiddle)
        nm.setStyleSheet("font-size: 13.5px; font-weight: 600;")
        nm_row.addWidget(nm, 1)
        active_id = snap.get("active_line_id") or ""
        if l.get("id") == active_id and snap.get("state") == "running":
            chip = QLabel("使用中")
            chip.setStyleSheet(f"background: {c['accent_soft']}; color: {c['accent']}; border-radius: 7px; padding: 1px 7px; font-size: 11px; font-weight: 700;")
            nm_row.addWidget(chip)
        if l.get("auto"):
            tag = QLabel("自动")
            tag.setStyleSheet(f"background: {c['hover']}; color: {c['text2']}; border-radius: 7px; padding: 1px 7px; font-size: 11px;")
            nm_row.addWidget(tag)
        nm_row.addStretch(0)
        col.addLayout(nm_row)
        sub = ElidedLabel(f"{KIND_LABEL.get(kind, kind)} · {l.get('address', '')}", Qt.ElideMiddle)
        sub.setProperty("class", "muted")
        col.addWidget(sub)
        if l.get("note"):
            note = ElidedLabel(l["note"], Qt.ElideRight)
            note.setProperty("class", "faint")
            col.addWidget(note)
        hl.addLayout(col, 1)

        # 结果列
        res = QVBoxLayout()
        res.setSpacing(4)
        res.setAlignment(Qt.AlignVCenter | Qt.AlignRight)
        ms = l.get("ms")
        st_text = l.get("status", "未测速")
        usable = bool(l.get("usable"))
        slow = bool(l.get("slow"))
        status = QLabel(st_text)
        status.setAlignment(Qt.AlignRight)
        if usable:
            colr = c["success"]
        elif slow:
            colr = c["warn"]
        elif l.get("cooldown", 0) > 0:
            colr = c["warn"]
        else:
            colr = c["text3"]
        status.setStyleSheet(f"color: {colr}; font-weight: 700; font-size: 13px;")
        res.addWidget(status)
        # 评分条（过慢 / 不可用 置灰）
        bar = QFrame()
        bar.setFixedSize(74, 5)
        bar.setStyleSheet(f"background: {c['border']}; border-radius: 2px; border: none;")
        score = float(l.get("score", 0) or 0) if (usable or slow) else 0.0
        pct = max(0.06, min(1.0, score / 6.0)) if score > 0 else 0.0
        inner = QFrame(bar)
        inner.setFixedHeight(5)
        inner.setFixedWidth(int(74 * pct) if pct else 0)
        grad = (
            f"qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {c['accent']}, stop:1 {c['accent2']})"
            if usable
            else f"qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {c['warn']}, stop:1 {c['warn']})"
        )
        inner.setStyleSheet(f"background: {grad}; border-radius: 2px; border: none;")
        res.addWidget(bar, 0, Qt.AlignRight)
        hl.addLayout(res)

        # 开关 / 删除
        sw = ToggleSwitch(checked=bool(l.get("enabled", True)))
        sw.toggled.connect(lambda on, lid=l.get("id"): self._toggle(lid, on))
        hl.addWidget(sw)
        if not l.get("auto"):
            del_btn = make_button("", "trash", cls="danger")
            del_btn.setToolTip("删除这条自定义线路")
            del_btn.clicked.connect(lambda _=False, lid=l.get("id"), name=l.get("name", ""): self._confirm_delete(lid, name))
            hl.addWidget(del_btn)
        return card

    def _toggle(self, line_id: str, enabled: bool) -> None:
        self.engine.set_line_enabled(line_id, enabled)
        self._fp = None
        self.window.request_snapshot()
        QTimer.singleShot(100, self.window.request_snapshot)