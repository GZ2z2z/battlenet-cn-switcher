from __future__ import annotations

import argparse
import ctypes
import sys

from PySide6.QtCore import QLockFile
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from bnet_switcher.autostart import run_first_time_auto_setup
from bnet_switcher.battlenet_paths import resolve_paths
from bnet_switcher.profile_manager import ProfileManager
from bnet_switcher.ui.app_controller import SwitcherController
from bnet_switcher.ui.theme import create_app_icon


def _enable_dpi_awareness() -> None:
    try:
        # PER_MONITOR_AWARE_V2 (-4)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="国服暴雪战网多用户无感切换器")
    parser.add_argument("--minimized", action="store_true", help="启动后仅驻留托盘与战网悬浮控件")
    parser.add_argument(
        "--startup",
        action="store_true",
        help="开机静默监听模式：驻留托盘等待战网启动，不主动拉起战网",
    )
    parser.add_argument(
        "--init-only",
        action="store_true",
        help="仅执行新电脑自动识别与初始化配置后退出",
    )
    args = parser.parse_args(argv)

    if args.init_only:
        mgr = ProfileManager()
        report = run_first_time_auto_setup(mgr, force=True)
        print("Battle.net:", report.battlenet_exe or "未检测到")
        print("Desktop shortcut:", report.shortcut_path or "创建失败")
        return 0

    _enable_dpi_awareness()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("暴雪战网多用户切换器")
    app.setWindowIcon(create_app_icon())

    paths = resolve_paths()
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(paths.data_dir / "switcher.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        if not args.minimized and not args.startup:
            sock = QLocalSocket()
            sock.connectToServer("bnet_cn_switcher_ipc")
            if sock.waitForConnected(400):
                sock.write(b"SHOW_MANAGER")
                sock.waitForBytesWritten(300)
                sock.disconnectFromServer()
                return 0
            QMessageBox.information(
                None,
                "已在运行",
                "暴雪战网多用户切换器已经在后台运行，请在系统托盘或战网右上角查看。",
            )
        return 0

    controller = SwitcherController(
        app,
        start_minimized=args.minimized or args.startup,
        watch_only=args.startup,
    )
    # Keep controller alive for the lifetime of the event loop
    app._switcher_controller = controller  # type: ignore[attr-defined]
    exit_code = app.exec()
    lock.unlock()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
