from __future__ import annotations

import ctypes
import subprocess
import threading
from datetime import datetime
from pathlib import Path

from bnet_switcher.battlenet_paths import get_project_root
from bnet_switcher.win_tracker import (
    _PROCESSENTRY32W,
    _TH32CS_SNAPPROCESS,
    EVENT_OBJECT_SHOW,
    EVENT_SYSTEM_FOREGROUND,
    EVENT_SYSTEM_MINIMIZEEND,
    WinEventHookRunner,
    create_manual_reset_event,
    get_process_exe_name,
    get_window_pid,
    list_battlenet_pids,
    signal_and_close_event,
    wait_for_pids_exit,
)

_kernel32 = ctypes.windll.kernel32
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_ERROR_ALREADY_EXISTS = 183
_MUTEX_NAME = "Local\\BattleNetCnSwitcherWatcher_Mutex"


def _log_watcher(msg: str) -> None:
    try:
        log_file = get_project_root() / "data" / "watcher.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        line = f"[{datetime.now().isoformat(timespec='seconds')}] {msg}\n"
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def is_switcher_running() -> bool:
    """Return True if bnet-switcher.exe is currently running."""
    snap = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snap == _INVALID_HANDLE_VALUE:
        return False
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if _kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                if entry.szExeFile.lower() == "bnet-switcher.exe":
                    return True
                if not _kernel32.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        _kernel32.CloseHandle(snap)
    return False


def launch_switcher_minimized(root: Path | None = None) -> None:
    """Launch bnet-switcher in silent minimized mode without a console window."""
    base = root or get_project_root()
    gui_exe = base / ".venv" / "Scripts" / "bnet-switcher.exe"
    if gui_exe.is_file():
        cmd = [str(gui_exe), "--minimized"]
    else:
        pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
        cmd = [str(pythonw), "-m", "bnet_switcher.main", "--minimized"]

    subprocess.Popen(
        cmd,
        cwd=str(base),
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )
    _log_watcher(f"Launched switcher: {' '.join(cmd)}")


class BattleNetEventWatcher:
    """Event-driven watcher using Win32 SetWinEventHook + kernel process wait (zero polling)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._session_active = False
        self._pid_cache: dict[int, bool] = {}
        self._stop_event = create_manual_reset_event()
        self._exit_thread: threading.Thread | None = None
        self._hook_runner = WinEventHookRunner(
            event_ranges=[
                (EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
                (EVENT_SYSTEM_MINIMIZEEND, EVENT_SYSTEM_MINIMIZEEND),
                (EVENT_OBJECT_SHOW, EVENT_OBJECT_SHOW),
            ],
            on_event=self._on_win_event,
        )

    def _is_bnet_pid(self, pid: int) -> bool:
        if pid <= 0:
            return False
        cached = self._pid_cache.get(pid)
        if cached is not None:
            return cached
        is_bnet = get_process_exe_name(pid) == "battle.net.exe"
        if len(self._pid_cache) > 512:
            self._pid_cache.clear()
        self._pid_cache[pid] = is_bnet
        return is_bnet

    def _on_win_event(self, _event: int, hwnd: int) -> None:
        pid = get_window_pid(hwnd)
        if not self._is_bnet_pid(pid):
            return
        self.handle_battlenet_detected()

    def handle_battlenet_detected(self) -> bool:
        """Activate switcher once per Battle.net session and arm kernel process-exit wait."""
        with self._lock:
            if self._session_active:
                return False
            self._session_active = True

        if not is_switcher_running():
            launch_switcher_minimized()

        self._start_exit_waiter()
        return True

    def _start_exit_waiter(self) -> None:
        if self._exit_thread is not None and self._exit_thread.is_alive():
            return

        def _wait_loop() -> None:
            while True:
                pids = list_battlenet_pids()
                if not pids:
                    break
                exited = wait_for_pids_exit(pids, stop_event=self._stop_event)
                if not exited:
                    return
                # Re-check once in case Battle.net spawned a replacement child during exit/restart
                if not list_battlenet_pids():
                    break
            with self._lock:
                self._session_active = False
                self._pid_cache.clear()

        self._exit_thread = threading.Thread(target=_wait_loop, daemon=True)
        self._exit_thread.start()

    def run(self) -> None:
        _log_watcher("Event watcher started (SetWinEventHook + kernel wait)")
        # Handle case where Battle.net is already open when watcher starts
        if list_battlenet_pids():
            self.handle_battlenet_detected()
        try:
            self._hook_runner.run()
        finally:
            signal_and_close_event(self._stop_event)

    def stop(self) -> None:
        self._hook_runner.stop()


def main() -> int:
    mutex = _kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if not mutex:
        return 1
    if _kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(mutex)
        return 0
    try:
        BattleNetEventWatcher().run()
    finally:
        _kernel32.CloseHandle(mutex)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
