from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QPoint, QThread, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QSystemTrayIcon

from bnet_switcher.autostart import (
    repair_desktop_shortcut_if_hijacked,
    run_first_time_auto_setup,
)
from bnet_switcher.models import AppSettings, OverlayAnchor
from bnet_switcher.process_ctrl import (
    is_battlenet_running,
    launch_battlenet,
    list_running_blizzard_games,
)
from bnet_switcher.profile_manager import ProfileManager
from bnet_switcher.ui.manager_window import AccountManagerWindow, ProfileEditDialog
from bnet_switcher.ui.overlay_pill import AccountPopupMenu, OverlayPill
from bnet_switcher.ui.theme import create_app_icon
from bnet_switcher.win_tracker import (
    EVENT_OBJECT_DESTROY,
    EVENT_OBJECT_HIDE,
    EVENT_OBJECT_LOCATIONCHANGE,
    EVENT_SYSTEM_FOREGROUND,
    EVENT_SYSTEM_MINIMIZEEND,
    EVENT_SYSTEM_MINIMIZESTART,
    EVENT_SYSTEM_MOVESIZEEND,
    EVENT_SYSTEM_MOVESIZESTART,
    BattleNetWindowState,
    WinEventHookRunner,
    close_handle,
    create_manual_reset_event,
    find_battlenet_main_window,
    get_process_exe_name,
    get_window_pid,
    list_battlenet_pids,
    place_window_above_target,
    signal_event,
    wait_for_pids_exit,
)


class _WorkerThread(QThread):
    """Runs blocking Battle.net stop/snapshot/launch transitions off the UI thread."""

    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], object], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn()
            self.finished_ok.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class _WinEventThread(QThread):
    """OS-interrupt WinEventHook thread emitting signals on window/foreground changes."""

    window_event_received = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._runner = WinEventHookRunner(
            event_ranges=[
                (EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
                (EVENT_SYSTEM_MOVESIZESTART, EVENT_SYSTEM_MOVESIZEEND),
                (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND),
                (EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE),
                (EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_LOCATIONCHANGE),
            ],
            on_event=self._on_raw_event,
        )
        self._pid_cache: dict[int, bool] = {}

    def _on_raw_event(self, event: int, hwnd: int) -> None:
        if event in (
            EVENT_SYSTEM_FOREGROUND,
            EVENT_SYSTEM_MINIMIZESTART,
            EVENT_SYSTEM_MINIMIZEEND,
        ):
            self.window_event_received.emit()
            return
        pid = get_window_pid(hwnd)
        if pid <= 0:
            return
        is_bnet = self._pid_cache.get(pid)
        if is_bnet is None:
            is_bnet = get_process_exe_name(pid) == "battle.net.exe"
            if len(self._pid_cache) > 512:
                self._pid_cache.clear()
            self._pid_cache[pid] = is_bnet
        if is_bnet:
            self.window_event_received.emit()

    def run(self) -> None:
        self._runner.run()

    def stop(self) -> None:
        self._runner.stop()
        self.wait(1500)


class _ProcessExitThread(QThread):
    """Kernel WaitForMultipleObjects waiter for Battle.net.exe termination."""

    battlenet_exited = Signal()
    battlenet_detected = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._stop_event = create_manual_reset_event()
        self._wake_event = create_manual_reset_event()

    def arm(self) -> None:
        signal_event(self._wake_event)

    def run(self) -> None:
        import ctypes
        import ctypes.wintypes as w

        k32 = ctypes.windll.kernel32
        while True:
            pids = list_battlenet_pids()
            if pids:
                self.battlenet_detected.emit()
                exited = wait_for_pids_exit(pids, stop_event=self._stop_event)
                if not exited:
                    break
                if not list_battlenet_pids():
                    self.battlenet_exited.emit()
                continue

            # Sleep in kernel wait until arm() or stop() is signaled
            arr = (w.HANDLE * 2)(w.HANDLE(self._wake_event), w.HANDLE(self._stop_event))
            res = k32.WaitForMultipleObjects(2, arr, False, 0xFFFFFFFF)
            if int(res) == 1:  # _stop_event
                break
            k32.ResetEvent(w.HANDLE(self._wake_event))

    def stop(self) -> None:
        signal_event(self._stop_event)
        self.wait(1500)
        close_handle(self._stop_event)
        close_handle(self._wake_event)


class SwitcherController(QObject):
    """Coordinates ProfileManager, Win32 overlay tracking, tray icon, and manager window."""

    def __init__(
        self,
        app: QApplication,
        start_minimized: bool = False,
        watch_only: bool = False,
    ) -> None:
        super().__init__()
        self.app = app
        self.manager = ProfileManager()
        self._auto_setup_report = run_first_time_auto_setup(self.manager)
        if not self._auto_setup_report.performed:
            repair_desktop_shortcut_if_hijacked(self.manager.settings.battlenet_exe_path)
        self._watch_only = watch_only
        self._worker: _WorkerThread | None = None
        self._is_busy = False
        self._last_bnet_win: BattleNetWindowState | None = None
        self._bnet_seen_running = is_battlenet_running()

        self.pill = OverlayPill()
        self.popup = AccountPopupMenu()
        self.window = AccountManagerWindow()
        self._setup_ipc_server()
        self._setup_tray()
        self._wire_signals()

        self._refresh_all_views(
            "当前状态：就绪（正在监听战网窗口）" if watch_only else "当前状态：就绪"
        )

        if (
            not watch_only
            and self.manager.settings.auto_launch_battlenet_on_start
            and not is_battlenet_running()
        ):
            exe = self.manager.resolve_battlenet_exe()
            if exe is not None:
                try:
                    launch_battlenet(exe)
                    self._bnet_seen_running = True
                except OSError:
                    pass

        if not start_minimized and not self.manager.profiles:
            self.show_manager_window()
            if self._auto_setup_report.performed:
                if self._auto_setup_report.battlenet_exe is not None:
                    bnet_msg = f"已自动识别战网：\n{self._auto_setup_report.battlenet_exe}"
                else:
                    bnet_msg = "暂未自动检测到 Battle.net.exe，请在“绑定与设置”中手动指定路径。"
                lnk_msg = (
                    f"\n\n已为您在桌面创建启动快捷方式：\n{self._auto_setup_report.shortcut_path}"
                    if self._auto_setup_report.shortcut_path
                    else ""
                )
                hint_msg = (
                    "\n\n检测到您当前已登录战网，可直接点击“保存当前已登录账号”完成第一个账号绑定！"
                    if self._auto_setup_report.has_live_session
                    else ""
                )
                QMessageBox.information(
                    self.window,
                    "首次自动配置完成",
                    f"{bnet_msg}{lnk_msg}{hint_msg}",
                )

        self._exit_grace_timer = QTimer(self)
        self._exit_grace_timer.setSingleShot(True)
        self._exit_grace_timer.setInterval(4000)
        self._exit_grace_timer.timeout.connect(self._on_exit_grace_timeout)

        self._event_thread = _WinEventThread(self)
        self._event_thread.window_event_received.connect(self._schedule_overlay_sync)
        self._event_thread.start()

        self._exit_waiter = _ProcessExitThread(self)
        self._exit_waiter.battlenet_detected.connect(self._on_battlenet_detected)
        self._exit_waiter.battlenet_exited.connect(self._on_battlenet_exited)
        self._exit_waiter.start()

        self._sync_pending = False
        self._sync_overlay_now()

    def _setup_ipc_server(self) -> None:
        QLocalServer.removeServer("bnet_cn_switcher_ipc")
        self._ipc_server = QLocalServer(self)
        self._ipc_server.newConnection.connect(self._on_ipc_connection)
        self._ipc_server.listen("bnet_cn_switcher_ipc")

    def _on_ipc_connection(self) -> None:
        conn = self._ipc_server.nextPendingConnection()
        if conn is None:
            return
        if conn.waitForReadyRead(200):
            msg = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip()
            if msg == "SHOW_MANAGER":
                self.show_manager_window()
        conn.close()

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(create_app_icon(), self)
        self.tray.setToolTip("国服暴雪战网多用户切换器")
        self.tray_menu = QMenu()
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()
        self._rebuild_tray_menu()

    def _rebuild_tray_menu(self) -> None:
        self.tray_menu.clear()
        for p in self.manager.profiles:
            prefix = "● " if p.profile_id == self.manager.active_profile_id else "○ "
            act = QAction(f"{prefix}{p.display_title}", self.tray_menu)
            act.setEnabled(not self._is_busy)
            pid = p.profile_id
            act.triggered.connect(lambda _c=False, target_id=pid: self.request_switch(target_id))
            self.tray_menu.addAction(act)

        if self.manager.profiles:
            self.tray_menu.addSeparator()

        act_cap = QAction("保存当前已登录账号", self.tray_menu)
        act_cap.setEnabled(not self._is_busy)
        act_cap.triggered.connect(self.request_capture_current)
        self.tray_menu.addAction(act_cap)

        act_add = QAction("登录并添加新账号", self.tray_menu)
        act_add.setEnabled(not self._is_busy)
        act_add.triggered.connect(self.request_add_new)
        self.tray_menu.addAction(act_add)

        act_open = QAction("打开管理与设置界面", self.tray_menu)
        act_open.triggered.connect(self.show_manager_window)
        self.tray_menu.addAction(act_open)

        self.tray_menu.addSeparator()
        act_quit = QAction("退出切换器", self.tray_menu)
        act_quit.triggered.connect(self.quit_app)
        self.tray_menu.addAction(act_quit)

    def _wire_signals(self) -> None:
        self.pill.clicked.connect(self._show_popup_under_pill)
        self.pill.drag_finished.connect(self._on_pill_dragged)
        self.pill.open_manager_requested.connect(self.show_manager_window)
        self.pill.reset_position_requested.connect(self._reset_overlay_anchor)
        self.pill.hide_overlay_requested.connect(self._hide_overlay_from_menu)

        self.popup.switch_requested.connect(self.request_switch)
        self.popup.capture_requested.connect(self.request_capture_current)
        self.popup.add_new_requested.connect(self.request_add_new)
        self.popup.open_manager_requested.connect(self.show_manager_window)

        self.window.switch_requested.connect(self.request_switch)
        self.window.capture_requested.connect(self.request_capture_current)
        self.window.add_new_requested.connect(self.request_add_new)
        self.window.edit_requested.connect(self._on_edit_profile)
        self.window.move_requested.connect(self._on_move_profile)
        self.window.delete_requested.connect(self._on_delete_profile)
        self.window.launch_bnet_requested.connect(self._on_launch_bnet)
        self.window.settings_changed.connect(self._on_settings_changed)
        self.window.reset_overlay_requested.connect(self._reset_overlay_anchor)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_manager_window()

    def show_manager_window(self) -> None:
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def _refresh_all_views(self, status_text: str) -> None:
        active = self.manager.get_active_profile()
        pill_text = active.pill_title if active else "切换账号"
        self.pill.set_status_text(pill_text, busy=self._is_busy)
        self.window.refresh(
            self.manager.profiles,
            self.manager.active_profile_id,
            self.manager.settings,
            status_text,
            is_busy=self._is_busy,
        )
        self._rebuild_tray_menu()

    def _schedule_overlay_sync(self) -> None:
        if self._sync_pending:
            return
        self._sync_pending = True
        QTimer.singleShot(0, self._flush_overlay_sync)

    def _flush_overlay_sync(self) -> None:
        self._sync_pending = False
        self._sync_overlay_now()

    def _on_battlenet_detected(self) -> None:
        self._bnet_seen_running = True
        self._exit_grace_timer.stop()
        self._schedule_overlay_sync()

    def _on_battlenet_exited(self) -> None:
        self._last_bnet_win = None
        if self.pill.isVisible() and not self.popup.isVisible():
            self.pill.hide()
        if (
            self._bnet_seen_running
            and not self._watch_only
            and not self._is_busy
            and self.manager.settings.bind_exit_with_battlenet
        ):
            self._exit_grace_timer.start()

    def _on_exit_grace_timeout(self) -> None:
        if (
            not self._watch_only
            and not self._is_busy
            and self.manager.settings.bind_exit_with_battlenet
            and not is_battlenet_running()
        ):
            self.quit_app()

    def _sync_overlay_now(self) -> None:
        if not self.manager.settings.overlay_anchor.enabled:
            if self.pill.isVisible():
                self.pill.hide()
            return

        win = find_battlenet_main_window()
        if win is None:
            self._last_bnet_win = None
            if self.pill.isVisible() and not self.popup.isVisible():
                self.pill.hide()
            return

        self._bnet_seen_running = True
        self._exit_grace_timer.stop()
        self._exit_waiter.arm()
        self._last_bnet_win = win
        anchor = self.manager.settings.overlay_anchor
        scale = win.scale
        phys_x = win.right - int(anchor.offset_from_right * scale)
        phys_y = win.top + int(anchor.offset_from_top * scale)

        # Keep pill inside Battle.net window bounds horizontally
        dpr = self.pill.devicePixelRatioF() or 1.0
        pill_phys_w = int(self.pill.width() * dpr)
        pill_phys_h = int(self.pill.height() * dpr)
        phys_x = max(win.left + 8, min(phys_x, win.right - pill_phys_w - 8))
        phys_y = max(win.top + 2, min(phys_y, win.bottom - pill_phys_h - 8))

        if not self.pill.isVisible():
            self.pill.show()
        if not self.pill._dragging:
            place_window_above_target(int(self.pill.winId()), win.hwnd, phys_x, phys_y)

    def _show_popup_under_pill(self) -> None:
        self.popup.populate(
            self.manager.profiles,
            self.manager.active_profile_id,
            is_busy=self._is_busy,
        )
        pos = self.pill.mapToGlobal(QPoint(0, self.pill.height() + 4))
        # Ensure popup stays on screen horizontally
        screen = self.app.screenAt(pos) or self.app.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            x = max(avail.left() + 4, min(pos.x(), avail.right() - self.popup.width() - 4))
            y = min(pos.y(), avail.bottom() - self.popup.height() - 4)
            pos = QPoint(x, y)
        self.popup.move(pos)
        self.popup.show()
        self.popup.raise_()

    def _on_pill_dragged(self, phys_x: int, phys_y: int) -> None:
        if self._last_bnet_win is None:
            return
        scale = self._last_bnet_win.scale
        offset_right = max(140, int((self._last_bnet_win.right - phys_x) / scale))
        offset_top = max(2, min(120, int((phys_y - self._last_bnet_win.top) / scale)))
        self.manager.settings.overlay_anchor.offset_from_right = offset_right
        self.manager.settings.overlay_anchor.offset_from_top = offset_top
        self.manager.save_store()

    def _reset_overlay_anchor(self) -> None:
        self.manager.settings.overlay_anchor = OverlayAnchor(
            offset_from_right=370, offset_from_top=8, enabled=True
        )
        self.manager.save_store()
        self._refresh_all_views("已重置悬浮按钮到右上角默认位置")
        self._sync_overlay_now()

    def _hide_overlay_from_menu(self) -> None:
        self.manager.settings.overlay_anchor.enabled = False
        self.manager.save_store()
        self.pill.hide()
        self._refresh_all_views("已隐藏悬浮按钮（可在管理设置中重新开启）")

    def _check_running_games_policy(self) -> tuple[bool, bool]:
        """Return (proceed, force_close_games)."""
        games = list_running_blizzard_games()
        if not games:
            return True, False
        policy = self.manager.settings.game_running_policy
        if policy == "keep_game":
            return True, False
        if policy == "close_game":
            return True, True

        names = "、".join(games)
        box = QMessageBox(self.window if self.window.isVisible() else None)
        box.setWindowTitle("检测到暴雪游戏正在运行")
        box.setText(f"当前正在运行：{names}\n切换战网账号需要重启战网客户端，请选择处理方式：")
        box.addButton("仅重启战网（保留游戏）", QMessageBox.ButtonRole.AcceptRole)
        btn_close = box.addButton("关闭游戏并切换", QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_cancel:
            return False, False
        return True, clicked == btn_close

    def request_switch(self, profile_id: str) -> None:
        if self._is_busy:
            return
        target = self.manager.get_profile(profile_id)
        if target is None:
            return
        proceed, close_games = self._check_running_games_policy()
        if not proceed:
            return

        self._run_async(
            busy_text=f"正在切换到 [{target.display_title}] ...",
            fn=lambda: self.manager.switch_to_profile(profile_id, force_close_games=close_games),
            on_success=lambda prof: self._refresh_all_views(f"已无感切换至：{prof.display_title}"),
        )

    def request_capture_current(self) -> None:
        if self._is_busy:
            return
        active = self.manager.get_active_profile()
        hint, _ = self.manager.read_live_account_hint()
        if active is not None:
            ret = QMessageBox.question(
                self.window if self.window.isVisible() else None,
                "保存/更新账号快照",
                f"当前已关联账号 [{active.display_title}]。\n"
                "选择“是”更新其最新登录凭证；选择“否”将当前战网登录态另存为新账号。",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
            )
            if ret == QMessageBox.StandardButton.Cancel:
                return
            if ret == QMessageBox.StandardButton.Yes:
                self._run_async(
                    busy_text=f"正在更新 [{active.display_title}] 快照...",
                    fn=lambda: self.manager.capture_current_profile(
                        alias=active.alias,
                        battletag=active.battletag,
                        note=active.note,
                        overwrite_profile_id=active.profile_id,
                    ),
                    on_success=lambda prof: self._refresh_all_views(
                        f"已更新账号快照：{prof.display_title}"
                    ),
                )
                return

        dlg = ProfileEditDialog(
            "保存当前已登录账号",
            alias="",
            hint=f"检测到战网本地记录：{hint}" if hint else "将短暂重启战网以完整保存登录凭证",
            parent=self.window if self.window.isVisible() else None,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        alias, tag, note = dlg.values()
        self._run_async(
            busy_text=f"正在保存账号 [{alias}] ...",
            fn=lambda: self.manager.capture_current_profile(alias=alias, battletag=tag, note=note),
            on_success=lambda prof: self._refresh_all_views(f"已保存新账号：{prof.display_title}"),
        )

    def request_add_new(self) -> None:
        if self._is_busy:
            return
        if not self.manager.active_profile_id and self.manager.has_live_auth_session():
            ret = QMessageBox.question(
                self.window if self.window.isVisible() else None,
                "先保存当前账号？",
                "检测到战网当前已有已登录会话，但尚未保存到切换器中。\n"
                "若直接添加新账号，当前未保存的会话将被清空。\n是否先保存当前账号？",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
            )
            if ret == QMessageBox.StandardButton.Cancel:
                return
            if ret == QMessageBox.StandardButton.Yes:
                self.request_capture_current()
                return

        proceed, close_games = self._check_running_games_policy()
        if not proceed:
            return

        def _after_clean_launch(_res: object) -> None:
            self._refresh_all_views("请在战网登录新账号，完成后点击“保存当前已登录账号”")
            QMessageBox.information(
                self.window if self.window.isVisible() else None,
                "请登录新账号",
                "已为您启动干净的战网登录窗口。\n"
                "请在战网完成扫码/验证码登录（建议勾选自动登录），\n"
                "登录成功后点击悬浮按钮或管理界面的“保存当前已登录账号”即可完成绑定！",
            )

        self._run_async(
            busy_text="正在准备新账号空白登录环境...",
            fn=lambda: self.manager.prepare_new_account_login(force_close_games=close_games),
            on_success=_after_clean_launch,
        )

    def _on_edit_profile(self, profile_id: str, alias: str, battletag: str, note: str) -> None:
        prof = self.manager.update_profile_metadata(profile_id, alias, battletag, note)
        self._refresh_all_views(f"已更新账号信息：{prof.display_title}")

    def _on_move_profile(self, profile_id: str, delta: int) -> None:
        self.manager.move_profile(profile_id, delta)
        self._refresh_all_views("已调整账号顺序")

    def _on_delete_profile(self, profile_id: str) -> None:
        self.manager.delete_profile(profile_id)
        self._refresh_all_views("已删除账号快照")

    def _on_launch_bnet(self) -> None:
        exe = self.manager.resolve_battlenet_exe()
        if exe is None:
            QMessageBox.warning(self.window, "提示", "未找到 Battle.net.exe，请在“绑定与设置”中指定路径。")
            return
        launch_battlenet(exe)
        self._bnet_seen_running = True
        self._exit_waiter.arm()
        self._refresh_all_views("已启动战网客户端")

    def _on_settings_changed(self, settings: AppSettings) -> None:
        self.manager.settings = settings
        self.manager.save_store()
        self._refresh_all_views("设置已保存")
        self._sync_overlay_now()

    def _run_async(
        self,
        busy_text: str,
        fn: Callable[[], object],
        on_success: Callable[[object], None],
    ) -> None:
        self._is_busy = True
        self._refresh_all_views(busy_text)

        worker = _WorkerThread(fn, self)
        self._worker = worker

        def _ok(res: object) -> None:
            self._is_busy = False
            self._exit_grace_timer.stop()
            self._bnet_seen_running = True
            self._exit_waiter.arm()
            self._worker = None
            on_success(res)

        def _err(msg: str) -> None:
            self._is_busy = False
            self._exit_grace_timer.stop()
            self._exit_waiter.arm()
            self._worker = None
            self._refresh_all_views(f"操作失败：{msg}")
            QMessageBox.critical(
                self.window if self.window.isVisible() else None,
                "操作失败",
                msg,
            )

        worker.finished_ok.connect(_ok)
        worker.failed.connect(_err)
        worker.start()

    def quit_app(self) -> None:
        self._exit_grace_timer.stop()
        self._event_thread.stop()
        self._exit_waiter.stop()
        self._ipc_server.close()
        self.pill.hide()
        self.popup.hide()
        self.tray.hide()
        self.app.quit()
