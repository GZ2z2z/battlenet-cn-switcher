from __future__ import annotations

import os
import subprocess
import sys

from bnet_switcher.win_tracker import (
    _HWND_TOP,
    create_manual_reset_event,
    get_process_exe_name,
    resolve_z_insert_after,
    signal_and_close_event,
    wait_for_pids_exit,
)


def test_resolve_z_insert_after_places_overlay_between_prev_and_target() -> None:
    # Already right above target and non-topmost -> no Z-order change needed
    assert resolve_z_insert_after(10, 20, prev_hwnd=10, prev_is_topmost=False, overlay_is_topmost=False) == (
        False,
        None,
    )
    # Normal window (e.g. Chrome=99) is above Battle.net=20 -> insert directly after Chrome
    assert resolve_z_insert_after(10, 20, prev_hwnd=99, prev_is_topmost=False, overlay_is_topmost=False) == (
        False,
        99,
    )
    # Battle.net is top of normal band (prev is 0 or topmost) -> insert at HWND_TOP, clear topmost if set
    assert resolve_z_insert_after(10, 20, prev_hwnd=0, prev_is_topmost=False, overlay_is_topmost=True) == (
        True,
        _HWND_TOP,
    )
    assert resolve_z_insert_after(10, 20, prev_hwnd=55, prev_is_topmost=True, overlay_is_topmost=False) == (
        False,
        _HWND_TOP,
    )


def test_get_process_exe_name_for_current_process() -> None:
    name = get_process_exe_name(os.getpid())
    assert name.endswith(".exe")
    assert "python" in name


def test_wait_for_pids_exit_on_child_process() -> None:
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.15)"])
    stop_ev = create_manual_reset_event()
    try:
        exited = wait_for_pids_exit({proc.pid}, stop_event=stop_ev)
        assert exited is True
        proc.wait(timeout=2)
    finally:
        signal_and_close_event(stop_ev)
