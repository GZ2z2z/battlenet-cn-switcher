from __future__ import annotations

from pathlib import Path

import pytest

from bnet_switcher import autostart
from bnet_switcher.battlenet_paths import BattleNetPaths
from bnet_switcher.models import AccountProfile
from bnet_switcher.profile_manager import ProfileManager


def test_get_startup_command_points_to_watcher() -> None:
    cmd = autostart.get_startup_command()
    assert "bnet-watcher.exe" in cmd or "bnet_switcher.watcher" in cmd


def test_card_labels_deduplicates_hint_and_picks_friendly_pill_title() -> None:
    p1 = AccountProfile(
        profile_id="acc_1",
        alias="086****6137",
        battletag="小号",
        account_hint="086****6137",
    )
    assert p1.pill_title == "小号"
    assert p1.card_labels() == ("小号", "086****6137")

    p2 = AccountProfile(
        profile_id="acc_2",
        alias="炉石大号",
        battletag="迪亚波罗#53917",
        account_hint="89***@qq.com",
    )
    assert p2.pill_title == "炉石大号"
    assert p2.card_labels() == ("炉石大号", "迪亚波罗#53917 · 89***@qq.com")


def test_first_time_auto_setup_detects_bnet_and_marks_initialized(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    appdata = tmp_path / "roaming" / "Battle.net"
    local = tmp_path / "local" / "Battle.net"
    data_dir = tmp_path / "data"
    paths = BattleNetPaths(
        appdata_bnet=appdata,
        localappdata_bnet=local,
        bnet_config_file=appdata / "Battle.net.config",
        browser_caches_dir=local / "BrowserCaches",
        browser_common_dir=local / "BrowserCaches" / "common",
        local_prefs_file=local / "BrowserCaches" / "LocalPrefs.json",
        cached_data_db=local / "CachedData.db",
        project_root=tmp_path,
        data_dir=data_dir,
        profiles_dir=data_dir / "profiles",
        backup_dir=data_dir / "backup",
        index_file=data_dir / "store.json",
    )
    fake_bnet = tmp_path / "Battle.net.exe"
    fake_bnet.write_bytes(b"MZ")
    fake_lnk = tmp_path / "Desktop" / "暴雪战网(多用户切换).lnk"

    mgr = ProfileManager(
        paths=paths,
        reg_exporter=dict,
        reg_importer=lambda _d: None,
        reg_clearer=lambda: None,
    )
    monkeypatch.setattr(mgr, "resolve_battlenet_exe", lambda: fake_bnet)
    monkeypatch.setattr(autostart, "create_desktop_shortcut", lambda _exe="": fake_lnk)

    report = autostart.run_first_time_auto_setup(mgr)
    assert report.performed is True
    assert report.battlenet_exe == fake_bnet
    assert report.shortcut_path == fake_lnk
    assert mgr.settings.first_run_initialized is True
    assert mgr.settings.battlenet_exe_path == str(fake_bnet)

    # Second call should be a no-op unless force=True
    report2 = autostart.run_first_time_auto_setup(mgr)
    assert report2.performed is False


def test_is_shortcut_hijacked_detects_rewritten_target_and_writable(tmp_path: Path) -> None:
    expected = tmp_path / "pythonw.exe"
    expected.write_bytes(b"")
    other = tmp_path / "Battle.net Launcher.exe"
    other.write_bytes(b"")

    assert (
        autostart.is_shortcut_hijacked(
            str(expected), "-m bnet_switcher.main --minimized", True, expected, "-m bnet_switcher.main --minimized"
        )
        is False
    )
    assert (
        autostart.is_shortcut_hijacked(
            str(other), "-m bnet_switcher.main --minimized", True, expected, "-m bnet_switcher.main --minimized"
        )
        is True
    )
    assert (
        autostart.is_shortcut_hijacked(
            str(expected), "-m bnet_switcher.main --minimized", False, expected, "-m bnet_switcher.main --minimized"
        )
        is True
    )


def test_repair_shortcuts_repairs_start_menu_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desktop_lnk = tmp_path / "Desktop" / autostart.SHORTCUT_NAME
    start_lnk = tmp_path / "StartMenu" / autostart.SHORTCUT_NAME
    desktop_lnk.parent.mkdir(parents=True)
    start_lnk.parent.mkdir(parents=True)
    desktop_lnk.write_bytes(b"d")
    start_lnk.write_bytes(b"s")

    expected = tmp_path / "pythonw.exe"
    expected.write_bytes(b"")
    expected_args = "-m bnet_switcher.main --minimized"

    monkeypatch.setattr(autostart, "get_project_root", lambda: tmp_path)
    monkeypatch.setattr(autostart, "get_launcher_target", lambda minimized=True: (expected, expected_args))
    monkeypatch.setattr(autostart, "_ensure_local_icon_file", lambda _exe="": tmp_path / "switcher.ico")
    monkeypatch.setattr(
        autostart,
        "_get_shortcut_candidates",
        lambda: [("desktop", desktop_lnk), ("start_menu", start_lnk)],
    )
    monkeypatch.setattr(
        autostart,
        "_read_shortcut_target",
        lambda p: (
            (str(expected), expected_args, True)
            if p == desktop_lnk
            else (r"C:\Program Files (x86)\Battle.net\Battle.net Launcher.exe", expected_args, False)
        ),
    )

    repaired_paths: list[Path] = []
    monkeypatch.setattr(
        autostart,
        "_write_protected_shortcut",
        lambda lnk, *_args: repaired_paths.append(lnk) or lnk,
    )

    assert autostart.repair_desktop_shortcut_if_hijacked() is True
    assert repaired_paths == [start_lnk]
