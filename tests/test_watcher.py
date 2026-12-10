from __future__ import annotations

import pytest

from bnet_switcher import watcher


def test_event_watcher_triggers_once_per_session_and_resets_on_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launches: list[bool] = []
    monkeypatch.setattr(watcher, "is_switcher_running", lambda: False)
    monkeypatch.setattr(watcher, "launch_switcher_minimized", lambda: launches.append(True))
    monkeypatch.setattr(watcher, "get_window_pid", lambda hwnd: 1001 if hwnd == 1 else 2002)
    monkeypatch.setattr(
        watcher,
        "get_process_exe_name",
        lambda pid: "battle.net.exe" if pid == 1001 else "chrome.exe",
    )

    ew = watcher.BattleNetEventWatcher()
    # Prevent spawning real background waiter thread in unit test
    waiter_calls: list[bool] = []
    monkeypatch.setattr(ew, "_start_exit_waiter", lambda: waiter_calls.append(True))

    # Non-Battle.net window event -> ignored
    ew._on_win_event(0x8002, 2)
    assert len(launches) == 0

    # Battle.net window events -> triggers once for the session
    ew._on_win_event(0x8002, 1)
    ew._on_win_event(0x0003, 1)
    assert len(launches) == 1
    assert len(waiter_calls) == 1

    # Simulate Battle.net exit clearing session
    ew._session_active = False
    ew._on_win_event(0x8002, 1)
    assert len(launches) == 2
