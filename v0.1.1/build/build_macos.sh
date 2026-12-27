#!/usr/bin/env bash
# Orbit 轨道 v0.1.1 · macOS 打包脚本（在 v0.1.1 目录下运行）
# 产物：build/dist/Orbit.app 与 build/dist-installer/orbit-0.1.1-macos-<arch>.zip
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
BUILD="$ROOT/build"
PY="${PYTHON:-python3}"
export PYTHONDONTWRITEBYTECODE=1

echo "[1/4] 生成图标（需要 PySide6 + Pillow）..."
"$PY" "$BUILD/make_icon.py" || echo "  (跳过图标生成)"

echo "[2/4] 生成 .icns ..."
ICONSET="$BUILD/Orbit.iconset"
rm -rf "$ICONSET" && mkdir -p "$ICONSET"
SRC="$ROOT/orbit/assets/icons/orbit.png"
if [ -f "$SRC" ] && command -v sips >/dev/null 2>&1; then
  for sz in 16 32 64 128 256 512; do
    sips -z $sz $sz "$SRC" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
    sips -z $((sz*2)) $((sz*2)) "$SRC" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
  done
  iconutil -c icns "$ICONSET" -o "$BUILD/Orbit.icns" || true
  rm -rf "$ICONSET"
fi
ICON_ARG=()
[ -f "$BUILD/Orbit.icns" ] && ICON_ARG=(--icon "$BUILD/Orbit.icns")

echo "[3/4] PyInstaller 打包 .app ..."
"$PY" -m PyInstaller --noconfirm --clean --windowed --name Orbit \
  --osx-bundle-identifier "com.anim.orbit" \
  "${ICON_ARG[@]}" \
  --paths "$ROOT" \
  --distpath "$BUILD/dist" --workpath "$BUILD/work" --specpath "$BUILD" \
  "$ROOT/run.py"

echo "[4/4] 压缩为 zip ..."
mkdir -p "$BUILD/dist-installer"
ARCH="$(uname -m)"
OUT="$BUILD/dist-installer/orbit-0.1.1-macos-${ARCH}.zip"
( cd "$BUILD/dist" && ditto -c -k --sequesterRsrc --keepParent "Orbit.app" "$OUT" 2>/dev/null || zip -qry "$OUT" "Orbit.app" )
rm -rf "$BUILD/work" "$BUILD/Orbit.icns"
echo "完成：$OUT"