from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import subprocess
import time
from pathlib import Path

BLIZZARD_GAME_EXES = (
    "Hearthstone.exe",
    "Wow.exe",
    "WowClassic.exe",
    "WowT.exe",
    "WowB.exe",
    "Diablo IV.exe",
    "Overwatch.exe",
    "HeroesOfTheStorm_x64.exe",
    "SC2_x64.exe",
    "Warcraft III.exe",
    "StarCraft.exe",
    "D2R.exe",
)

from bnet_switcher.win_tracker import list_battlenet_pids, list_running_pids_by_exe

_user32 = ctypes.windll.user32
_WM_CLOSE = 0x0010


def _list_running_image_pids(image_name: str) -> list[int]:
    key = image_name.lower()
    return list_running_pids_by_exe({key}).get(key, [])


def is_battlenet_running() -> bool:
    """Return True if any Battle.net.exe process is currently running."""
    return bool(list_battlenet_pids())


def list_running_blizzard_games() -> list[str]:
    """Return names of currently running Blizzard game executables."""
    targets = {name.lower(): name for name in BLIZZARD_GAME_EXES}
    found = list_running_pids_by_exe(set(targets.keys()))
    return sorted(targets[k] for k in found)


def close_running_games(game_exes: list[str]) -> None:
    """Force-terminate specified running game executables."""
    for exe in game_exes:
        subprocess.run(
            ["taskkill", "/F", "/T", "/IM", exe],
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _send_wm_close_to_battlenet() -> None:
    pids = set(_list_running_image_pids("Battle.net.exe"))
    if not pids:
        return

    enum_proc_type = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        pid = w.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and _user32.IsWindowVisible(hwnd):
            _user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
        return True

    _user32.EnumWindows(enum_proc_type(_callback), 0)


def stop_battlenet(lock_file: Path | None = None, timeout_sec: float = 8.0) -> bool:
    """Close all Battle.net.exe processes and wait until file locks are released."""
    if is_battlenet_running():
        _send_wm_close_to_battlenet()
        deadline = time.monotonic() + min(2.5, timeout_sec * 0.4)
        while time.monotonic() < deadline and is_battlenet_running():
            time.sleep(0.15)

        if is_battlenet_running():
            subprocess.run(
                ["taskkill", "/F", "/T", "/IM", "Battle.net.exe"],
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

    end_time = time.monotonic() + timeout_sec
    while time.monotonic() < end_time:
        if not is_battlenet_running() and _is_file_unlocked(lock_file):
            return True
        time.sleep(0.15)
    return not is_battlenet_running()


def _is_file_unlocked(lock_file: Path | None) -> bool:
    if lock_file is None or not lock_file.exists():
        return True
    try:
        with lock_file.open("a+b"):
            return True
    except OSError:
        return False


def launch_battlenet(exe_path: Path) -> None:
    """Start Battle.net.exe detached."""
    if not exe_path.is_file():
        raise FileNotFoundError(f"找不到战网可执行文件: {exe_path}")
    subprocess.Popen(
        [str(exe_path)],
        cwd=str(exe_path.parent),
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )
