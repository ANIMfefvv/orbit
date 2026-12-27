"""设置页：模式 / 外观 / 证书 / 常规 / 桌宠 / 高级 / 关于。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core import config, settings as settings_mod, syscfg
from .. import icons, theme
from ..widgets import Card, ElidedLabel, HLine, Segmented, SwitchRow, ToggleSwitch, UnitSpin, make_button

MODE_INFO = [
    ("auto", "自动选择", "有管理员权限且根证书已信任时用 hosts 模式，否则用 PAC 模式 —— 推荐"),
    ("pac", "PAC 模式", "设置系统 PAC，浏览器访问 GitHub 时自动走本机代理，无需管理员权限"),
    ("system", "系统代理", "设置系统 HTTP 代理为 127.0.0.1:38457，所有程序都可走代理"),
    ("hosts", "hosts 模式", "修改 hosts 把 GitHub 域名指向本机，需管理员权限 + 已信任根证书（最彻底）"),
    ("dns", "DNS 模式", "把网卡 DNS 改成 127.0.0.1，需管理员权限 + 已信任根证书"),
    ("proxy", "本机正向代理", "只启动本地代理端口 38457，由其它软件自行设置代理时使用"),
]


class ModeRow(QFrame):
    def __init__(self, mode: str, title: str, desc: str, selected: bool, on_click, parent=None):
        super().__init__(parent)
        self.mode = mode
        self._on_click = on_click
        self.setCursor(Qt.PointingHandCursor)
        self._selected = selected
        self._hover = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(10)
        self.dot = QLabel()
        self.dot.setFixedSize(18, 18)
        self.dot.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.dot, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title = QLabel(title)
        self.title.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.desc = QLabel(desc)
        self.desc.setProperty("class", "muted")
        self.desc.setWordWrap(True)
        col.addWidget(self.title)
        col.addWidget(self.desc)
        lay.addLayout(col, 1)
        self._restyle()

    def set_selected(self, v: bool) -> None:
        self._selected = v
        self._restyle()

    def _restyle(self) -> None:
        c = theme.colors()
        if self._selected:
            self.setStyleSheet(f"ModeRow {{ background: {c['accent_soft']}; border-radius: 10px; border: none; }}")
            self.dot.setStyleSheet(f"background: {c['accent']}; border-radius: 9px; color: white; font-size: 11px; font-weight: 700;")
            self.dot.setText("✓")
        elif self._hover:
            self.setStyleSheet(f"ModeRow {{ background: {c['hover']}; border-radius: 10px; border: none; }}")
            self.dot.setStyleSheet(f"border: 1.5px solid {c['border_strong']}; border-radius: 9px; background: transparent;")
            self.dot.setText("")
        else:
            self.setStyleSheet("ModeRow { background: transparent; border: none; }")
            self.dot.setStyleSheet(f"border: 1.5px solid {c['border_strong']}; border-radius: 9px; background: transparent;")
            self.dot.setText("")

    def enterEvent(self, ev):
        self._hover = True
        self._restyle()

    def leaveEvent(self, ev):
        self._hover = False
        self._restyle()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton and callable(self._on_click):
            self._on_click(self.mode)


class SettingsPage(QWidget):
    def __init__(self, engine, window, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.window = window
        self.settings = engine.settings
        self._mode_rows: dict[str, ModeRow] = {}
        self._doctor_busy = False
        self._doctor_report = None
        self._build()

    def _card(self, title: str) -> tuple[Card, QVBoxLayout]:
        card = Card()
        card.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)
        t = QLabel(title)
        t.setProperty("class", "cardTitle")
        lay.addWidget(t)
        return card, lay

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
        root.setSpacing(14)

        title = QLabel("设置")
        title.setProperty("class", "pageTitle")
        root.addWidget(title)

        # ── 加速模式 ──
        card, lay = self._card("加速模式")
        cur_mode = str(self.settings.get("mode") or "auto")
        for mode, name, desc in MODE_INFO:
            row = ModeRow(mode, name, desc, mode == cur_mode, self._select_mode)
            self._mode_rows[mode] = row
            lay.addWidget(row)
        root.addWidget(card)

        # ── 外观 ──
        card, lay = self._card("外观")
        row = QHBoxLayout()
        row.setSpacing(10)
        lbl = QLabel("主题")
        lbl.setStyleSheet("font-weight: 600;")
        row.addWidget(lbl)
        sub = QLabel("跟随系统会随 Windows 深浅色自动切换")
        sub.setProperty("class", "muted")
        row.addWidget(sub, 1)
        theme_pref = str(self.settings.get("theme") or "system")
        idx = {"system": 0, "light": 1, "dark": 2}.get(theme_pref, 0)
        self.theme_seg = Segmented(["跟随系统", "浅色", "深色"], current=idx)
        self.theme_seg.changed.connect(self._change_theme)
        row.addWidget(self.theme_seg)
        lay.addLayout(row)
        root.addWidget(card)

        # ── 证书与安全 ──
        card, lay = self._card("证书与安全")
        self.cert_row = QWidget()
        cr = QVBoxLayout(self.cert_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.setSpacing(6)
        self.cert_status = QLabel("状态：检测中…")
        self.cert_status.setStyleSheet("font-weight: 600;")
        self.cert_info = QLabel("")
        self.cert_info.setProperty("class", "muted")
        self.cert_info.setWordWrap(True)
        self.cert_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cr.addWidget(self.cert_status)
        cr.addWidget(self.cert_info)
        lay.addWidget(self.cert_row)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_install = make_button("安装根证书", "shield", cls="primary")
        self.btn_install.clicked.connect(self.window.install_certificate)
        btns.addWidget(self.btn_install)
        self.btn_uninstall = make_button("移除根证书")
        self.btn_uninstall.clicked.connect(self.window.uninstall_certificate)
        btns.addWidget(self.btn_uninstall)
        btn_open = make_button("打开证书目录", "folder")
        btn_open.clicked.connect(self.engine.open_cert_folder)
        btns.addWidget(btn_open)
        btns.addStretch(1)
        lay.addLayout(btns)
        hint = QLabel("安装时会弹出一次 Windows 确认框（询问是否信任「Orbit」根证书），点「是」即可；移除证书不会影响已安装的程序。")
        hint.setProperty("class", "faint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        root.addWidget(card)

        # ── 常规 ──
        card, lay = self._card("常规")
        self.sw_autostart = SwitchRow("开机自动启动", "登录 Windows 后在后台自动运行 Orbit（默认只驻留托盘，不弹窗）", False)
        self.sw_autostart.toggled.connect(self._toggle_autostart)
        lay.addWidget(self.sw_autostart)
        lay.addWidget(HLine())
        api_row = QHBoxLayout()
        api_row.setSpacing(10)
        api_col = QVBoxLayout()
        api_col.setSpacing(1)
        api_t = QLabel("刷新线路间隔")
        api_t.setStyleSheet("font-weight: 600;")
        api_d = QLabel("每隔多少秒重新发现节点并测速（10～600 秒）")
        api_d.setProperty("class", "muted")
        api_col.addWidget(api_t)
        api_col.addWidget(api_d)
        api_row.addLayout(api_col, 1)
        self.sp_refresh = UnitSpin("秒", width=96)
        self.sp_refresh.spin.setRange(10, 600)
        self.sp_refresh.spin.setValue(int(float(self.settings.get("refresh_interval", 30) or 30)))
        self.sp_refresh.spin.valueChanged.connect(self._change_refresh)
        api_row.addWidget(self.sp_refresh)
        lay.addLayout(api_row)
        lay.addWidget(HLine())
        lat_row = QHBoxLayout()
        lat_row.setSpacing(10)
        lat_col = QVBoxLayout()
        lat_col.setSpacing(1)
        lat_t = QLabel("线路延迟上限")
        lat_t.setStyleSheet("font-weight: 600;")
        lat_d = QLabel("只使用延迟不超过这个值的线路；更慢的会被标为「过慢」并排除在自动加速之外（默认 150 毫秒）")
        lat_d.setProperty("class", "muted")
        lat_d.setWordWrap(True)
        lat_col.addWidget(lat_t)
        lat_col.addWidget(lat_d)
        lat_row.addLayout(lat_col, 1)
        self.sp_latency = UnitSpin("ms", width=96)
        self.sp_latency.spin.setRange(20, 2000)
        self.sp_latency.spin.setSingleStep(10)
        self.sp_latency.spin.setValue(int(float(self.settings.get("max_latency_ms", 150) or 150)))
        self.sp_latency.spin.valueChanged.connect(self._change_latency)
        lat_row.addWidget(self.sp_latency)
        lay.addLayout(lat_row)
        root.addWidget(card)

        # ── 桌宠 ──
        card, lay = self._card("桌宠 · 星灵小机器人")
        self.sw_pet = SwitchRow("显示星灵桌宠", "一只住在桌面上的原创小机器人：会跟着加速状态换表情，可以拖动、点击互动", bool(self.settings.get("pet_enabled", True)))
        self.sw_pet.toggled.connect(self._toggle_pet)
        lay.addWidget(self.sw_pet)
        prow = QHBoxLayout()
        lbl = QLabel("桌宠大小")
        lbl.setStyleSheet("font-weight: 600;")
        prow.addWidget(lbl)
        prow.addStretch(1)
        size_pref = str(self.settings.get("pet_size") or "m")
        self.size_seg = Segmented(["小", "中", "大"], current={"s": 0, "m": 1, "l": 2}.get(size_pref, 1))
        self.size_seg.changed.connect(self._change_pet_size)
        prow.addWidget(self.size_seg)
        lay.addLayout(prow)
        root.addWidget(card)

        # ── 高级 ──
        card, lay = self._card("高级 · 本机 API")
        self.sw_api = SwitchRow("启用本机 API", "供其它脚本 / 桌面组件读取状态或控制加速（仅监听 127.0.0.1，需要 Bearer Token）", bool(self.settings.get("api_enabled", True)))
        self.sw_api.toggled.connect(self._toggle_api)
        lay.addWidget(self.sw_api)
        token_row = QHBoxLayout()
        token_row.setSpacing(8)
        tl = QLabel("API Token")
        tl.setStyleSheet("font-weight: 600;")
        token_row.addWidget(tl)
        self.token_edit = QLineEdit(str(self.settings.get("api_token") or ""))
        self.token_edit.setReadOnly(True)
        self.token_edit.setStyleSheet("font-family: Consolas, monospace;")
        token_row.addWidget(self.token_edit, 1)
        copy_btn = make_button("复制", cls="ghost")
        copy_btn.clicked.connect(self._copy_token)
        token_row.addWidget(copy_btn)
        lay.addLayout(token_row)
        self.api_hint = QLabel("")
        self.api_hint.setProperty("class", "faint")
        self.api_hint.setWordWrap(True)
        self.api_hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.api_hint)
        root.addWidget(card)

        # ── 体检与诊断 ──
        card, lay = self._card("体检与诊断")
        doc_desc = QLabel(
            "检查系统残留（上次没还原干净的 PAC / 代理 / hosts / git 配置）、端口占用、根证书、"
            "线路真伪（证书域名 + HTTP 校验）以及经代理访问 GitHub 的连通性；发现残留会顺手修好。"
        )
        doc_desc.setProperty("class", "muted")
        doc_desc.setWordWrap(True)
        lay.addWidget(doc_desc)
        dbtns = QHBoxLayout()
        dbtns.setSpacing(8)
        self.btn_doctor = make_button("一键体检与修复", "shield", cls="primary")
        self.btn_doctor.clicked.connect(self.run_doctor)
        dbtns.addWidget(self.btn_doctor)
        self.btn_doctor_export = make_button("导出诊断包", "folder")
        self.btn_doctor_export.clicked.connect(self.export_doctor)
        dbtns.addWidget(self.btn_doctor_export)
        dbtns.addStretch(1)
        lay.addLayout(dbtns)
        self.doctor_out = QLabel("尚未体检。点「一键体检与修复」大约 5～10 秒出结果；诊断包会保存在数据目录的 diagnose 子目录。")
        self.doctor_out.setProperty("class", "faint")
        self.doctor_out.setWordWrap(True)
        self.doctor_out.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.doctor_out)
        root.addWidget(card)

        # ── 关于 ──
        card, lay = self._card("关于 Orbit 轨道")
        from .. import icons as _icons

        logo_row = QHBoxLayout()
        logo_row.setSpacing(12)
        lg = QLabel()
        lg.setPixmap(_icons.logo_pixmap(44))
        logo_row.addWidget(lg)
        lcol = QVBoxLayout()
        lcol.setSpacing(1)
        nm = QLabel(f"Orbit 轨道 · v{config.VERSION}")
        nm.setStyleSheet("font-size: 15px; font-weight: 700;")
        desc = ElidedLabel("开源免费的 GitHub 加速器 + 桌面小工具 · GPL-3.0 · © ANIM", Qt.ElideRight)
        desc.setProperty("class", "muted")
        lcol.addWidget(nm)
        lcol.addWidget(desc)
        logo_row.addLayout(lcol, 1)
        gh = make_button("GitHub", "github")
        gh.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(config.REPO_URL)))
        logo_row.addWidget(gh)
        open_log = make_button("打开日志目录", "folder")
        open_log.clicked.connect(self.window.open_data_dir)
        logo_row.addWidget(open_log)
        lay.addLayout(logo_row)
        root.addWidget(card)
        root.addStretch(1)

    # ───────── 事件 ─────────
    def _select_mode(self, mode: str) -> None:
        self.settings["mode"] = mode
        self.window.save_settings()
        for m, row in self._mode_rows.items():
            row.set_selected(m == mode)
        self.window.on_mode_changed()

    def _change_theme(self, idx: int) -> None:
        pref = ("system", "light", "dark")[idx]
        self.settings["theme"] = pref
        self.window.save_settings()
        self.window.apply_theme_pref(pref)

    def _toggle_autostart(self, on: bool) -> None:
        ok = syscfg.set_autostart(on)
        if ok:
            self.settings["autostart"] = on
            self.window.save_settings()
        else:
            self.sw_autostart.set_checked(not on)

    def _change_refresh(self, val: int) -> None:
        self.settings["refresh_interval"] = float(val)
        self.window.save_settings()

    def _change_latency(self, val: int) -> None:
        self.settings["max_latency_ms"] = int(val)
        self.window.save_settings()
        self.window.request_snapshot()

    def _toggle_pet(self, on: bool) -> None:
        self.settings["pet_enabled"] = bool(on)
        self.window.save_settings()
        self.window.apply_pet_settings()

    def _change_pet_size(self, idx: int) -> None:
        self.settings["pet_size"] = ("s", "m", "l")[idx]
        self.window.save_settings()
        self.window.apply_pet_settings()

    def _toggle_api(self, on: bool) -> None:
        self.settings["api_enabled"] = bool(on)
        self.window.save_settings()
        self.window.apply_api_settings()

    def _copy_token(self) -> None:
        QGuiApplication.clipboard().setText(self.token_edit.text())
        self.api_hint.setText("已复制到剪贴板。调用示例：curl -H \"Authorization: Bearer <token>\" http://127.0.0.1:38458/status")

    # ───────── 体检与诊断 ─────────
    def _doctor_busy_set(self, busy: bool) -> None:
        self._doctor_busy = busy
        for b in (getattr(self, "btn_doctor", None), getattr(self, "btn_doctor_export", None)):
            try:
                if b is not None:
                    b.setEnabled(not busy)
            except Exception:
                pass

    def run_doctor(self) -> None:
        if getattr(self, "_doctor_busy", False):
            return
        self._doctor_busy_set(True)
        self.doctor_out.setText("正在体检…（会探测线路并尝试经代理访问 GitHub，约 5～10 秒）")
        from ...core import doctor

        def work():
            return doctor.run_checks(engine=self.engine, online=True, fix=True)

        def done(res):
            self._doctor_busy_set(False)
            if isinstance(res, Exception):
                self.doctor_out.setText(f"体检失败：{type(res).__name__}: {res}")
                return
            self._doctor_report = res
            self.doctor_out.setText(res.text())
            cnt = res.counts()
            overall = {"ok": "一切正常", "warn": f"{cnt['warn']} 项需要注意", "fail": f"{cnt['fail']} 项需要处理"}[res.overall()]
            try:
                self.window.toast(f"体检完成：{overall}")
            except Exception:
                pass

        self.window.run_bg(work, after=done)

    def export_doctor(self) -> None:
        if getattr(self, "_doctor_busy", False):
            return
        self._doctor_busy_set(True)
        self.doctor_out.setText("正在体检并打包诊断信息…（约 5～10 秒）")
        from ...core import doctor

        def work():
            return doctor.export_package(engine=self.engine)

        def done(res):
            self._doctor_busy_set(False)
            if isinstance(res, Exception):
                self.doctor_out.setText(f"导出失败：{type(res).__name__}: {res}")
                return
            self.doctor_out.setText(f"诊断包已导出：{res}\n（包含体检报告、脱敏后的设置与最近日志，可直接发给维护者排查）")
            try:
                self.window.toast("诊断包已导出")
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(res.parent)))
            except Exception:
                pass

        self.window.run_bg(work, after=done)

    # ───────── 数据刷新（低频：切到设置页时） ─────────
    def tick(self, snap: dict) -> None:
        trusted = bool(snap.get("ca_trusted"))
        c = theme.colors()
        if trusted:
            self.cert_status.setText("状态：已信任 ✓  —— 可启用 hosts / DNS 模式与 MITM 完整加速")
            self.cert_status.setStyleSheet(f"font-weight: 700; color: {c['success']};")
            self.btn_install.setEnabled(False)
            self.btn_uninstall.setEnabled(True)
        else:
            self.cert_status.setText("状态：未信任  —— 当前以隧道透传方式加速（不解密 HTTPS）")
            self.cert_status.setStyleSheet(f"font-weight: 700; color: {c['warn']};")
            self.btn_install.setEnabled(True)
            self.btn_uninstall.setEnabled(False)
        admin = "管理员" if snap.get("is_admin") else "普通用户"
        self.cert_info.setText(f"证书：CN=Orbit · 位置 {snap.get('cert_path', '')}\n当前权限：{admin}（hosts / DNS 模式需要管理员权限；普通用户可使用 PAC / 系统代理 / 正向代理）")
        api = snap.get("api") or {}
        if api.get("enabled", True) and api.get("port"):
            self.api_hint.setText(f"当前地址：http://127.0.0.1:{api['port']} · 共 {len(api.get('endpoints', []))} 个接口（/status /lines /achievements /pet /events …）")
        else:
            self.api_hint.setText("本机 API 当前未启用。")
        try:
            self.sw_autostart.set_checked(syscfg.autostart_enabled())
        except Exception:
            pass