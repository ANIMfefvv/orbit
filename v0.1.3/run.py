"""Orbit 轨道 · 启动脚本（源码运行 & 开机自启指向此文件，支持 --hidden 仅驻留托盘）。"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _main() -> int:
    try:
        from orbit.app import main
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"Orbit 启动失败：{exc}\n")
        if "--hidden" not in sys.argv:
            try:
                from PySide6.QtWidgets import QApplication, QMessageBox

                app = QApplication.instance() or QApplication(sys.argv[:1])
                QMessageBox.critical(None, "Orbit 轨道", f"启动失败：\n{exc}")
            except Exception:
                pass
        return 1
    return main(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(_main())