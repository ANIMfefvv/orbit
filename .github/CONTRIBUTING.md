# 贡献指南 · Contributing

感谢你愿意为 **Orbit 轨道** 出一份力！

## 开始之前

- 先搜索现有的 [Issues](https://github.com/ANIMfefvv/orbit/issues)，避免重复。
- 大改动请先开一个 Feature Request 讨论方向，再动手写代码。
- 安全问题请通过邮件私下联系维护者，不要公开提交 Issue。

## 开发环境

```bash
git clone https://github.com/ANIMfefvv/orbit.git
cd orbit/v0.1.0
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt -r requirements-dev.txt   # Windows
# .venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt      # macOS / Linux
```

自检（提交前请确保通过）：

```bash
python -m orbit.core.selftest            # 离线自检
python -m orbit.core.selftest --online   # 联网自检（需要网络）
```

无显示器环境跑界面冒烟（可选）：

```bash
QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:\Windows\Fonts python run.py --hidden
```

## 代码约定

- **版本目录**：每个版本一个文件夹（如 `v0.1.0/`），新版本从上一版复制后修改，不直接改动已发布版本。
- **内核与界面分离**：`orbit/core/` 不得导入 `PySide6`；界面代码只放在 `orbit/ui/`。
- **风格**：跟随现有代码——中文注释、类型标注、短函数、无第三方非必需依赖（保持轻量，不臃肿）。
- **主题**：界面颜色与字体通过 `orbit/ui/theme.py` 与 `common.py` 获取，不写死；确保浅色、深色两套主题都正常。
- **提交信息**：推荐 `feat:` / `fix:` / `docs:` / `style:` / `refactor:` / `chore:` 前缀，一句话说清改了什么。

## 提交 Pull Request

1. 从 `main` 开分支：`feat/简短描述` 或 `fix/简短描述`。
2. 完成改动并自测，同步更新 `CHANGELOG.md` 的「未发布」部分（如有）。
3. 描述中写清：改了什么、为什么、怎么验证的；界面改动请附截图（浅色 + 深色）。
4. 等待 CI 三个平台全部通过。

## 仓库目录速览

| 路径 | 作用 |
| --- | --- |
| `v0.1.0/orbit/core/` | 加速内核、证书、系统设置、成就、本机 API、自检 |
| `v0.1.0/orbit/ui/` | 主窗口、页面、桌宠、托盘、主题、提示音 |
| `v0.1.0/build/` | 打包配置与三端构建脚本 |
| `docs/` | 官网（GitHub Pages 静态站，中英双语） |

再次感谢你的贡献！ ✨