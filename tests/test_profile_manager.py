from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bnet_switcher import profile_manager as pm_mod
from bnet_switcher.battlenet_paths import BattleNetPaths
from bnet_switcher.profile_manager import (
    ProfileManager,
    extract_primary_account_entry,
    mask_account_name,
    merge_bnet_config_for_restore,
    sanitize_bnet_config_for_fresh_login,
)


def _make_fake_paths(tmp_path: Path) -> BattleNetPaths:
    appdata_bnet = tmp_path / "roaming" / "Battle.net"
    local_bnet = tmp_path / "local" / "Battle.net"
    browser_caches = local_bnet / "BrowserCaches"
    data_dir = tmp_path / "switcher_data"
    return BattleNetPaths(
        appdata_bnet=appdata_bnet,
        localappdata_bnet=local_bnet,
        bnet_config_file=appdata_bnet / "Battle.net.config",
        browser_caches_dir=browser_caches,
        browser_common_dir=browser_caches / "common",
        local_prefs_file=browser_caches / "LocalPrefs.json",
        cached_data_db=local_bnet / "CachedData.db",
        project_root=tmp_path,
        data_dir=data_dir,
        profiles_dir=data_dir / "profiles",
        backup_dir=data_dir / "backup",
        index_file=data_dir / "store.json",
    )


def test_mask_account_name_variants() -> None:
    assert mask_account_name("") == ""
    assert mask_account_name("player123@qq.com") == "pl***@qq.com"
    assert mask_account_name("13800138000") == "138****8000"
    assert mask_account_name("abc") == "a***c"


def test_extract_and_merge_bnet_config() -> None:
    cfg = {
        "Client": {
            "SavedAccountNames": "first@163.com,second@163.com",
            "AutoLogin": "true",
            "Install": {"DefaultInstallPath": "D:\\Games"},
        },
        "Games": {
            "hs_beta": {"ServerUid": "cn"},
            "wow": {"ServerUid": "cn"},
        },
    }
    assert extract_primary_account_entry(cfg) == "first@163.com"

    target = {
        "Client": {
            "SavedAccountNames": "old@163.com",
            "AutoLogin": "true",
            "Install": {"DefaultInstallPath": "C:\\Old"},
        },
        "Games": {"hs_beta": {"ServerUid": "old"}},
    }
    merged = merge_bnet_config_for_restore(target, cfg)
    assert merged["Client"]["SavedAccountNames"] == "old@163.com"
    assert merged["Client"]["Install"]["DefaultInstallPath"] == "D:\\Games"
    assert merged["Games"]["wow"]["ServerUid"] == "cn"
    assert merged["Games"]["hs_beta"]["ServerUid"] == "cn"

    fresh = sanitize_bnet_config_for_fresh_login(cfg)
    assert fresh["Client"]["SavedAccountNames"] == ""
    assert fresh["Client"]["AutoLogin"] == "true"
    assert fresh["Games"]["wow"]["ServerUid"] == "cn"


def test_capture_switch_and_prepare_new_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _make_fake_paths(tmp_path)
    fake_exe = tmp_path / "Battle.net.exe"
    fake_exe.write_bytes(b"MZ")

    # Fake in-memory HKCU registry state
    live_reg: dict[str, Any] = {
        "UnifiedAuth": {"AF4D730B": {"type": 3, "value": "YWNjX2E="}},
        "Identity": {"Identity": {"type": 3, "value": "aWRfYQ=="}},
        "EncryptionKey": {"CacheDatabase": {"type": 3, "value": "a2V5X2E="}},
    }

    launched: list[Path] = []
    monkeypatch.setattr(pm_mod, "is_battlenet_running", lambda: False)
    monkeypatch.setattr(pm_mod, "stop_battlenet", lambda **_kw: True)
    monkeypatch.setattr(pm_mod, "launch_battlenet", lambda exe: launched.append(exe))
    monkeypatch.setattr(pm_mod, "list_running_blizzard_games", list)
    monkeypatch.setattr(pm_mod, "find_battlenet_exe", lambda _cfg="": fake_exe)

    def _export() -> dict[str, Any]:
        return json.loads(json.dumps(live_reg))

    def _import(data: dict[str, Any]) -> None:
        live_reg.clear()
        live_reg.update(json.loads(json.dumps(data)))

    def _clear() -> None:
        live_reg["UnifiedAuth"] = {}
        live_reg["Identity"] = {}
        live_reg["EncryptionKey"] = {}

    # Seed Account A live files
    paths.appdata_bnet.mkdir(parents=True)
    paths.browser_common_dir.mkdir(parents=True)
    paths.bnet_config_file.write_text(
        json.dumps(
            {
                "Client": {"SavedAccountNames": "13800138001", "AutoLogin": "true"},
                "Games": {"hs_beta": {"ServerUid": "cn"}},
            }
        ),
        encoding="utf-8",
    )
    (paths.browser_common_dir / "Cookies").write_text("cookie-A", encoding="utf-8")
    (paths.browser_common_dir / "LOCK").write_text("", encoding="utf-8")
    paths.local_prefs_file.write_text('{"os_crypt":{"encrypted_key":"A"}}', encoding="utf-8")
    paths.cached_data_db.write_bytes(b"db-A")

    mgr = ProfileManager(
        paths=paths, reg_exporter=_export, reg_importer=_import, reg_clearer=_clear
    )
    prof_a = mgr.capture_current_profile(alias="主号", battletag="迪亚波罗#53917")
    assert prof_a.account_hint == "138****8001"
    assert mgr.active_profile_id == prof_a.profile_id
    # LOCK should not be copied into snapshot
    assert not (paths.profiles_dir / prof_a.profile_id / "browser_common" / "LOCK").exists()

    # Prepare new account login
    mgr.prepare_new_account_login()
    assert mgr.active_profile_id is None
    assert live_reg["UnifiedAuth"] == {}
    assert not paths.browser_common_dir.exists()
    fresh_cfg = json.loads(paths.bnet_config_file.read_text(encoding="utf-8"))
    assert fresh_cfg["Client"]["SavedAccountNames"] == ""
    assert fresh_cfg["Games"]["hs_beta"]["ServerUid"] == "cn"
    assert len(launched) == 1

    # Simulate user logging into Account B
    live_reg["UnifiedAuth"] = {"AF4D730B": {"type": 3, "value": "YWNjX2I="}}
    live_reg["Identity"] = {"Identity": {"type": 3, "value": "aWRfYg=="}}
    paths.browser_common_dir.mkdir(parents=True)
    (paths.browser_common_dir / "Cookies").write_text("cookie-B", encoding="utf-8")
    paths.bnet_config_file.write_text(
        json.dumps(
            {
                "Client": {"SavedAccountNames": "userb@163.com", "AutoLogin": "true"},
                "Games": {"hs_beta": {"ServerUid": "cn"}, "wow_classic": {"ServerUid": "cn"}},
            }
        ),
        encoding="utf-8",
    )
    prof_b = mgr.capture_current_profile(alias="小号")
    assert prof_b.account_hint == "us***@163.com"

    # Switch back to Account A and verify tokens + Cookies + newly installed wow_classic preserved
    mgr.switch_to_profile(prof_a.profile_id)
    assert mgr.active_profile_id == prof_a.profile_id
    assert live_reg["UnifiedAuth"]["AF4D730B"]["value"] == "YWNjX2E="
    assert (paths.browser_common_dir / "Cookies").read_text(encoding="utf-8") == "cookie-A"
    restored_cfg = json.loads(paths.bnet_config_file.read_text(encoding="utf-8"))
    assert restored_cfg["Client"]["SavedAccountNames"] == "13800138001"
    assert restored_cfg["Games"]["wow_classic"]["ServerUid"] == "cn"
    assert len(launched) == 2
