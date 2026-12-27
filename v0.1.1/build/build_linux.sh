#!/usr/bin/env bash
# Orbit 轨道 v0.1.1 · Linux 打包脚本（在 v0.1.1 目录下运行）
# 产物：build/dist/Orbit/Orbit 与 build/dist-installer/orbit-0.1.1-linux-<arch>.tar.gz
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
BUILD="$ROOT/build"
PY="${PYTHON:-python3}"
export PYTHONDONTWRITEBYTECODE=1

echo "[1/3] PyInstaller 打包 onedir ..."
"$PY" -m PyInstaller --noconfirm --clean --windowed --name Orbit \
  --paths "$ROOT" \
  --distpath "$BUILD/dist" --workpath "$BUILD/work" --specpath "$BUILD" \
  "$ROOT/run.py"

echo "[2/3] 附带 .desktop 启动器与应用图标 ..."
cp "$ROOT/orbit/assets/icons/orbit.png" "$BUILD/dist/Orbit/orbit.png"
cat > "$BUILD/dist/Orbit/install-desktop.sh" <<'EOF'
#!/usr/bin/env bash
# 把 Orbit 注册到当前用户的应用菜单（~/.local/share/applications）
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.local/share/applications"
mkdir -p "$DEST" "$HOME/.local/share/icons"
cp "$HERE/orbit.png" "$HOME/.local/share/icons/orbit.png"
cat > "$DEST/orbit.desktop" <<EOD
[Desktop Entry]
Type=Application
Name=Orbit 轨道
Comment=GitHub 加速器 + 星灵桌宠 + 桌面小工具
Exec="$HERE/Orbit" %U
Icon=$HOME/.local/share/icons/orbit.png
Terminal=false
Categories=Network;Utility;
StartupNotify=true
EOD
echo "已安装到 $DEST/orbit.desktop"
EOF
chmod +x "$BUILD/dist/Orbit/install-desktop.sh"

echo "[3/3] 打包 tar.gz ..."
mkdir -p "$BUILD/dist-installer"
ARCH="$(uname -m)"
OUT="$BUILD/dist-installer/orbit-0.1.1-linux-${ARCH}.tar.gz"
tar -C "$BUILD/dist" -czf "$OUT" Orbit
rm -rf "$BUILD/work"
echo "完成：$OUT"