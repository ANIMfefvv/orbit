"""生成应用图标：orbit.ico（多尺寸）+ orbit.png（256px）。

用法（在 v0.1.6 目录下）：
    python build/make_icon.py
依赖：PySide6 + Pillow（仅打包时使用，运行时不依赖）。
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

from orbit.ui import icons  # noqa: E402


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    pm = icons.logo_pixmap(size, dpr=1.0)
    p.drawPixmap(0, 0, pm)
    p.end()
    return img


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    out_dir = os.path.join(ROOT, "orbit", "assets", "icons")
    os.makedirs(out_dir, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    pil_imgs = []
    for s in sizes:
        qimg = render(s)
        ptr = qimg.constBits()
        data = bytes(ptr[: qimg.sizeInBytes()]) if hasattr(ptr, "__getitem__") else bytes(ptr)
        im = Image.frombuffer("RGBA", (s, s), data, "raw", "BGRA", 0, 1).copy()
        pil_imgs.append(im)
    big = pil_imgs[-1]
    big.save(os.path.join(out_dir, "orbit.png"))
    big.save(os.path.join(out_dir, "orbit.ico"), format="ICO", sizes=[(s, s) for s in sizes])
    print("written:", os.path.join(out_dir, "orbit.ico"), "and orbit.png")
    _ = app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())