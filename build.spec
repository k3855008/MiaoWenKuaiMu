# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for 妙文快幕 (MiaoWenKuaiMu) GUI.

本软件是开源项目 VideoCaptioner (GPL-3.0, by Weifeng) 的修改版本，
依 GPL-3.0 分发。

Build:  .venv/Scripts/pyinstaller build.spec --noconfirm
Output: dist/MiaoWenKuaiMu/MiaoWenKuaiMu.exe
"""

import os
from PyInstaller.utils.hooks import collect_submodules

# Collect every qfluentwidgets submodule (its __init__ re-exports dynamically
# in places and PyInstaller can miss components/window/multimedia subpackages).
hiddenimports = collect_submodules("qfluentwidgets") + [
    "modelscope",
    "modelscope.hub.snapshot_download",
    "modelscope.hub.callback",
    "yt_dlp",
    "diskcache",
    "langdetect",
    "json_repair",
    "pydub",
    "tenacity",
    "openai",
    "PIL",
    "fontTools",
    "psutil",
    "GPUtil",
    "platformdirs",
    "tomli",
]

datas = []
for _root, _dirs, _files in os.walk("resource"):
    # CPU/GPU 加速程序（Faster-Whisper-XXL，约 4.5GB）不随包分发：
    # 用户在模型管理里下载，默认解压到安装目录 bin/（config.py 冻结分支）。
    if "Faster-Whisper-XXL" in _dirs:
        _dirs.remove("Faster-Whisper-XXL")
    for _f in _files:
        datas.append((os.path.join(_root, _f), _root))

datas += [
    # Bundled fonts fallback (videocaptioner/resources/fonts).
    ("videocaptioner/resources", "videocaptioner/resources"),
    # LLM prompt templates loaded at runtime from the package path
    # (videocaptioner/core/prompts/**.md) — required for translate/optimize.
    ("videocaptioner/core/prompts", "videocaptioner/core/prompts"),
    # GPL-3.0 compliance: ship the full license text with the distribution.
    ("LICENSE", "."),
    # GPL-3.0 compliance: upstream attribution + modification notice.
    ("NOTICE.md", "."),
]

a = Analysis(
    ["videocaptioner/ui/main.py"],
    pathex=[os.path.abspath(".")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["torch", "torchaudio", "torchvision", "pytest", "pyright", "ruff"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MiaoWenKuaiMu",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # windowed GUI, no terminal
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="resource/assets/logo.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="MiaoWenKuaiMu",
)
