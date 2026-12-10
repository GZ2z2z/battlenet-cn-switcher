from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from bnet_switcher.ui.theme import create_app_icon

EXCLUDED_QT_MODULES = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSql",
    "PySide6.QtSvg",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtTest",
    "PySide6.QtXml",
]


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    build_dir = root / "build"
    dist_dir = root / "dist"
    build_dir.mkdir(exist_ok=True)
    dist_dir.mkdir(exist_ok=True)

    # Generate app icon cleanly via QIcon
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _app = QApplication([])
    icon_path = build_dir / "app_icon.ico"
    icon = create_app_icon(128)
    icon.pixmap(128, 128).save(str(icon_path), "ICO")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "BattleNet-CN-Switcher",
        "--icon",
        str(icon_path),
        "--paths",
        str(root / "src"),
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(build_dir / "work"),
        "--specpath",
        str(build_dir),
    ]
    for mod in EXCLUDED_QT_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(root / "src" / "bnet_switcher" / "main.py"))

    subprocess.run(cmd, check=True, cwd=str(root))
    out_exe = dist_dir / "BattleNet-CN-Switcher.exe"
    print(f"Built standalone executable: {out_exe} ({out_exe.stat().st_size / 1024 / 1024:.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
