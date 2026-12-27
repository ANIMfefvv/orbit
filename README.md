<div align="center">

<img src="docs/assets/img/screenshots/app-icon.png" width="112" alt="Orbit 轨道">

# Orbit 轨道

**让 GitHub 一路畅通。** 一个开源免费的 GitHub 加速器，<br>
一颗住在桌面上的星灵小机器人，再加一套陪你专注的小工具。

[![Version](https://img.shields.io/badge/version-0.1.6-5B6CF9?style=flat-square)](CHANGELOG.md)
[![License](https://img.shields.io/badge/license-GPL--3.0-8C94FF?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-FF7AD9?style=flat-square)](#下载)
[![Python](https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white)](v0.1.6/requirements.txt)

中文 · [English](README.en.md) · [官网](docs/index.html) · [更新日志](CHANGELOG.md) · [使用文档](docs/docs.html)

<img src="docs/assets/img/hero.png" width="780" alt="Orbit 星灵主视觉">

</div>

---

## 这是什么？

**Orbit 轨道** 是一款桌面应用：它让访问 GitHub 变快，同时用一颗原创的「星灵小机器人」桌宠、一套成就徽章墙和五件专注小工具，把等待加载的那些碎片时间变得有趣一点。

界面仿 **macOS 系统设置**：无边框圆角窗口、交通灯按钮、毛玻璃质感侧栏，配星蓝紫（`#5B6CF9 → #8C94FF`）主题色，跟随系统深浅色自动切换。**简洁、明了、美观、不臃肿**——整个应用只有五个页面。

> 本项目是对原 `ghx v2.1.1` 加速器的**完全重写**（Python 3.13 + PySide6），并非其分支；所有代码、美术与文案均为原创，仅保留功能思路。

---

## 亮点

| | |
| --- | --- |
| 🚀 **五种加速模式** | hosts、DNS、PAC、系统代理、本机正向代理，另有「自动选择」按权限与证书状态智能决定 |
| 🌐 **智能换线** | 自动发现 GitHub CDN 节点，TCP + TLS 双重测速，失效冷却、自动切到最快可用线路；达标 0 条时用较慢但可用的线路兜底，静态资源 / 头像等域名可借道共享线路 |
| 🔐 **安全降级** | 根证书未信任时只做原始 TCP 隧道透传（不解密 HTTPS）；信任后启用完整加速 |
| 🧹 **故障自愈** | 停止、退出或异常退出后的下次启动，自动还原 hosts / PAC / 系统代理 / DNS |
| 🩺 **体检与诊断** | 一键自查系统残留、证书、线路真伪（严格校验证书域名 + HTTP）与端到端连通性，可一键修复残留、导出诊断包 |
| 👾 **星灵桌宠** | 原创矢量星灵小机器人，纯代码绘制，透明置顶不抢焦点；随状态换表情，可点击、拖拽、右键互动 |
| 🏆 **成就系统** | 四档等级徽章墙（青铜 / 白银 / 黄金 / 钻石）与隐藏成就，数据驱动、解锁即庆祝；页面只显示已解锁数量 |
| ⏱ **五件小工具** | 番茄钟、秒表、倒计时、时钟（含五座世界城市）、闹钟——提示音实时合成，不依赖音频文件 |
| 💻 **三端代码** | Windows 实测（安装包 + 绿色版），macOS / Linux 适配与构建脚本齐备，GitHub Actions 三端自动构建 |
| 🔌 **本机 API** | `127.0.0.1:38458`，Bearer Token 鉴权，方便脚本、小组件与快捷指令联动 |

---

## 截图

<table>
  <tr>
    <td align="center"><img src="docs/assets/img/screenshots/dashboard-light.png" alt="首页 · 浅色"><br><sub>首页 —— 一个大按钮掌控加速</sub></td>
    <td align="center"><img src="docs/assets/img/screenshots/dashboard-dark.png" alt="首页 · 深色"><br><sub>首页 · 深色 —— 跟随系统切换</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/assets/img/screenshots/lines-light.png" alt="线路"><br><sub>线路 —— 测速、评分、独立开关</sub></td>
    <td align="center"><img src="docs/assets/img/screenshots/achievements-light.png" alt="成就"><br><sub>成就 —— 徽章墙与进度</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/assets/img/screenshots/tools-pomodoro-light.png" alt="番茄钟"><br><sub>小工具 —— 番茄钟</sub></td>
    <td align="center"><img src="docs/assets/img/screenshots/tools-clock-dark.png" alt="时钟"><br><sub>小工具 · 深色 —— 世界时钟</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/assets/img/screenshots/settings-light.png" alt="设置"><br><sub>设置 —— macOS 系统设置风格</sub></td>
    <td align="center"><img src="docs/assets/img/screenshots/pet-light.png" alt="星灵桌宠"><br><sub>星灵小机器人 —— 原创桌宠</sub></td>
  </tr>
</table>

更多截图与功能介绍请访问官网：[docs/index.html](docs/index.html)。

---

## 下载

### 直接安装（Windows 10 / 11 x64）

- 安装包（约 **29 MB**，普通用户权限即可安装，自动创建桌面图标与卸载项）：
  **`Orbit-Setup-0.1.6-x64.exe`**
- 发布页：<https://github.com/ANIMfefvv/orbit/releases>
- 本地构建产物位于 `v0.1.6/build/dist-installer/Orbit-Setup-0.1.6-x64.exe`（不随仓库提交，由 Releases 分发）。

### macOS / Linux

仓库内置构建脚本，运行后即可得到对应产物（macOS `.zip/.app`、Linux `.tar.gz` 附桌面启动器）；推送 `v*` 标签时 GitHub Actions 也会自动生成三端产物并发布到 Releases。

---

## 从源码运行

需要 **Python 3.11+**（推荐 3.13）与 Git。

```bash
git clone https://github.com/ANIMfefvv/orbit.git
cd orbit/v0.1.6

python -m venv .venv
# Windows
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python run.py
# macOS / Linux
# .venv/bin/python -m pip install -r requirements.txt && .venv/bin/python run.py
```

常用参数：

```bash
python run.py            # 正常启动主界面
python run.py --hidden   # 只驻留托盘与桌宠（开机自启即用此方式）
python -m orbit.core.selftest --online   # 联网自检：DNS / 测速 / 证书 / 代理 全链路
```

---

## 打包

| 平台 | 命令 | 产物 |
| --- | --- | --- |
| Windows | `powershell v0.1.6/build/build_windows.ps1` | `Orbit-Setup-0.1.6-x64.exe` + `dist/Orbit/Orbit.exe` |
| macOS | `bash v0.1.6/build/build_macos.sh` | `orbit-0.1.6-macos-<arch>.zip` |
| Linux | `bash v0.1.6/build/build_linux.sh` | `orbit-0.1.6-linux-<arch>.tar.gz` |

Windows 打包需要 [Inno Setup 6](https://jrsoftware.org/isinfo.php)（脚本会自动查找安装位置）。首次构建前安装开发依赖：`pip install -r requirements-dev.txt`。

---

## 仓库结构

```text
orbit/
├── README.md / README.en.md      # 中英文说明
├── LICENSE                       # GPL-3.0
├── CHANGELOG.md                  # 更新日志
├── .github/workflows/build.yml   # 自检 + 三端构建 + Release
├── docs/                         # 苹果风双语官网（GitHub Pages）
│   ├── index.html  features.html  download.html  changelog.html  docs.html
│   └── assets/{css,js,img}
└── v0.1.6/                       # 每个版本一个文件夹
    ├── run.py                    # 程序入口
    ├── requirements.txt / requirements-dev.txt
    ├── orbit/
    │   ├── app.py                # 装配层
    │   ├── core/                 # 加速内核（不依赖界面）：引擎、线路、证书、系统设置、成就、API、自检
    │   └── ui/                   # PySide6 界面：主窗口、各页面、桌宠、托盘、主题、提示音
    └── build/                    # PyInstaller spec、Inno Setup 脚本、三端构建脚本、图标生成
```

---

## 本机 API 速查

在「设置 → 高级 · 本机 API」启用并复制 Token，所有请求携带 `Authorization: Bearer <token>`：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/status` | 加速状态、模式、当前线路、流量统计 |
| POST | `/start` · `/stop` | 启动 / 停止加速 |
| GET | `/lines` | 线路列表与测速结果 |
| GET | `/achievements` | 成就指标与解锁状态 |
| GET | `/pet` | 桌宠状态与台词 |
| WS | `/events` | 事件流推送 |

---

## 文档与网站

- 官网（GitHub Pages → `docs/`）：`https://animfefvv.github.io/orbit/`（开启 Pages 后生效）
- 使用文档：[docs/docs.html](docs/docs.html)
- 更新日志：[CHANGELOG.md](CHANGELOG.md)

---

## 参与贡献

欢迎 Issue 与 Pull Request！提交前请阅读 [Contributing 说明](.github/CONTRIBUTING.md) 并选择对应模板。发现安全问题请勿公开提交 Issue。

---

## 许可证

[GPL-3.0](LICENSE) © 2026 ANIM

Orbit 轨道与 GitHub, Inc. 无任何关联。