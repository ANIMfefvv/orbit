# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 配置：Orbit 轨道 v0.1.2（Windows onedir）。

用法（在 v0.1.2 目录下）：
    pyinstaller --noconfirm --clean build/Orbit.spec
输出：build/dist/Orbit/Orbit.exe
"""
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
ICON = os.path.join(ROOT, "orbit", "assets", "icons", "orbit.ico")
VERSION = os.path.join(ROOT, "build", "version_info.txt")

HIDDEN = [
    "orbit.core.platform.win",
    "orbit.core.platform.macos",
    "orbit.core.platform.linux",
]

EXCLUDES = [
    "tkinter", "unittest", "pydoc_data",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtMultimedia", "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtSql",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtTest", "PySide6.QtDBus",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtPrintSupport", "PySide6.QtSensors",
    "PySide6.QtSerialPort", "PySide6.QtSvgWidgets", "PySide6.QtXml",
]

a = Analysis(
    [os.path.join(ROOT, "run.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=HIDDEN,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Orbit",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=VERSION,
    icon=[ICON],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Orbit",
)