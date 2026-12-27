# Orbit 轨道 · v0.1.6

本目录是 **v0.1.6** 版本的完整源码（程序本体、界面、打包脚本与依赖清单）。
仓库根目录的 `README.md` / `README.en.md` 有完整介绍，`CHANGELOG.md` 有本版本的全部更新内容，官网在 `../docs/`。

## 快速开始

```bash
# 需要 Python 3.11+（推荐 3.13）
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt     # Windows
# .venv/bin/python -m pip install -r requirements.txt       # macOS / Linux
.venv\Scripts\python run.py
```

| 命令 | 作用 |
| --- | --- |
| `python run.py` | 启动主界面 |
| `python run.py --hidden` | 只驻留托盘与桌宠（开机自启使用） |
| `python -m orbit.core.selftest --online` | 联网自检 |
| `powershell build/build_windows.ps1` | Windows：PyInstaller + Inno Setup 安装包 |
| `bash build/build_macos.sh` / `bash build/build_linux.sh` | macOS / Linux 构建 |

## 目录

```text
v0.1.6/
├── run.py                     # 入口
├── requirements.txt           # 运行依赖：PySide6、cryptography
├── requirements-dev.txt       # 打包依赖：pyinstaller、pillow
├── orbit/
│   ├── app.py                 # 装配：引擎 / API / 成就 / 主题 / 托盘 / 桌宠
│   ├── core/                  # 加速内核（不依赖界面）
│   └── ui/                    # PySide6 界面与桌宠
└── build/                     # 打包脚本、spec、Inno Setup 脚本、图标生成
```

## 数据目录

运行时数据保存在 `orbit-data/`（源码运行为本目录下，打包后为 exe 旁），可用环境变量 `ORBIT_HOME` 指定。
其中 `settings.json` 为设置、`achiev_state.json` 为成就、`tools.json` 为小工具数据、`cacert/` 为本地根证书、`orbit.log` 为日志。

## 许可证

GPL-3.0 © 2026 ANIM，详见仓库根目录 `LICENSE`。