from __future__ import annotations

import hashlib
import json
import shutil
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from bnet_switcher.battlenet_paths import BattleNetPaths, find_battlenet_exe, resolve_paths
from bnet_switcher.models import AccountProfile, AppSettings
from bnet_switcher.process_ctrl import (
    close_running_games,
    is_battlenet_running,
    launch_battlenet,
    list_running_blizzard_games,
    stop_battlenet,
)
from bnet_switcher.registry_state import (
    clear_auth_registry,
    compute_session_fingerprint,
    export_auth_registry,
    import_auth_registry,
    load_registry_snapshot,
    save_registry_snapshot,
)


def mask_account_name(raw: str) -> str:
    """Mask email or phone number for safe UI hint display."""
    text = raw.strip()
    if not text:
        return ""
    if "@" in text:
        local, domain = text.split("@", 1)
        head = local[:2] if len(local) >= 2 else local[:1]
        return f"{head}***@{domain}"
    if len(text) >= 7:
        return f"{text[:3]}****{text[-4:]}"
    if len(text) >= 3:
        return f"{text[0]}***{text[-1]}"
    return "***"


def extract_primary_account_entry(bnet_config: dict[str, Any]) -> str:
    """Extract the first SavedAccountNames entry from Battle.net.config."""
    client = bnet_config.get("Client")
    if not isinstance(client, dict):
        return ""
    saved = client.get("SavedAccountNames")
    if not isinstance(saved, str):
        return ""
    parts = [p.strip() for p in saved.split(",") if p.strip()]
    return parts[0] if parts else ""


def merge_bnet_config_for_restore(
    target_cfg: dict[str, Any],
    live_cfg: dict[str, Any] | None,
) -> dict[str, Any]:
    """Merge live game install paths into target profile's Battle.net.config."""
    merged = json.loads(json.dumps(target_cfg))
    if not live_cfg:
        return merged

    if isinstance(live_cfg.get("Games"), dict):
        merged_games = merged.setdefault("Games", {})
        if isinstance(merged_games, dict):
            for game_key, game_val in live_cfg["Games"].items():
                merged_games[game_key] = game_val

    live_client = live_cfg.get("Client")
    if isinstance(live_client, dict) and "Install" in live_client:
        merged_client = merged.setdefault("Client", {})
        if isinstance(merged_client, dict):
            merged_client["Install"] = live_client["Install"]

    return merged


def sanitize_bnet_config_for_fresh_login(live_cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Produce a clean Battle.net.config keeping game paths while clearing saved account list."""
    base = json.loads(json.dumps(live_cfg)) if live_cfg else {}
    client = base.setdefault("Client", {})
    if isinstance(client, dict):
        client["SavedAccountNames"] = ""
        client["AutoLogin"] = "true"
    return base


class ProfileManager:
    """Manages Battle.net CN account snapshots, persistence, and seamless switching."""

    def __init__(
        self,
        paths: BattleNetPaths | None = None,
        reg_exporter: Callable[[], dict[str, Any]] | None = None,
        reg_importer: Callable[[dict[str, Any]], None] | None = None,
        reg_clearer: Callable[[], None] | None = None,
    ) -> None:
        self.paths = paths or resolve_paths()
        self._export_reg = reg_exporter or export_auth_registry
        self._import_reg = reg_importer or import_auth_registry
        self._clear_reg = reg_clearer or (
            lambda: clear_auth_registry(("UnifiedAuth", "Identity", "EncryptionKey"))
        )

        self.paths.data_dir.mkdir(parents=True, exist_ok=True)
        self.paths.profiles_dir.mkdir(parents=True, exist_ok=True)
        self.paths.backup_dir.mkdir(parents=True, exist_ok=True)

        self.settings = AppSettings()
        self.profiles: list[AccountProfile] = []
        self.active_profile_id: str | None = None
        self.load_store()

    def load_store(self) -> None:
        if not self.paths.index_file.exists():
            self.save_store()
            return
        try:
            raw = json.loads(self.paths.index_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self.settings = AppSettings.from_dict(raw.get("settings") or {})
        self.active_profile_id = raw.get("active_profile_id")
        self.profiles = [
            AccountProfile.from_dict(item) for item in (raw.get("profiles") or [])
        ]
        self.profiles.sort(key=lambda p: (p.order, p.created_at))

    def save_store(self) -> None:
        payload = {
            "active_profile_id": self.active_profile_id,
            "settings": self.settings.to_dict(),
            "profiles": [p.to_dict() for p in self.profiles],
        }
        tmp = self.paths.index_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.paths.index_file)

    def get_profile(self, profile_id: str) -> AccountProfile | None:
        for p in self.profiles:
            if p.profile_id == profile_id:
                return p
        return None

    def get_active_profile(self) -> AccountProfile | None:
        if not self.active_profile_id:
            return None
        return self.get_profile(self.active_profile_id)

    def resolve_battlenet_exe(self) -> Path | None:
        return find_battlenet_exe(self.settings.battlenet_exe_path)

    def read_live_account_hint(self) -> tuple[str, str]:
        """Return (masked_hint, hint_hash) from live Battle.net.config without exposing secrets."""
        cfg = self._read_json_safe(self.paths.bnet_config_file)
        if not cfg:
            return "", ""
        entry = extract_primary_account_entry(cfg)
        if not entry:
            return "", ""
        digest = hashlib.sha256(entry.encode("utf-8")).hexdigest()[:12]
        return mask_account_name(entry), digest

    def has_live_auth_session(self) -> bool:
        """Return True if HKCU currently contains Battle.net UnifiedAuth or Identity tokens."""
        reg = self._export_reg()
        return bool(reg.get("UnifiedAuth") or reg.get("Identity"))

    def capture_current_profile(
        self,
        alias: str,
        battletag: str = "",
        note: str = "",
        overwrite_profile_id: str | None = None,
        restart_if_running: bool = True,
    ) -> AccountProfile:
        """Snapshot the currently logged-in Battle.net session as a profile."""
        was_running = is_battlenet_running()
        exe = self.resolve_battlenet_exe()
        if was_running and restart_if_running:
            self._ensure_battlenet_stopped()

        try:
            reg_data = self._export_reg()
            if not reg_data.get("UnifiedAuth") and not reg_data.get("Identity"):
                raise RuntimeError("未检测到有效的战网登录凭证，请先在战网完成登录后再保存。")

            hint, _ = self.read_live_account_hint()
            fp = compute_session_fingerprint(reg_data)
            now = datetime.now().isoformat(timespec="seconds")

            if overwrite_profile_id and (existing := self.get_profile(overwrite_profile_id)):
                profile = existing
                profile.alias = alias.strip() or profile.alias
                if battletag.strip():
                    profile.battletag = battletag.strip()
                profile.note = note.strip()
                profile.account_hint = hint or profile.account_hint
                profile.session_fingerprint = fp
                profile.last_used_at = now
            else:
                profile_id = f"acc_{uuid.uuid4().hex[:8]}"
                next_order = max((p.order for p in self.profiles), default=-1) + 1
                profile = AccountProfile(
                    profile_id=profile_id,
                    alias=alias.strip() or battletag.strip() or hint or f"账号{len(self.profiles) + 1}",
                    battletag=battletag.strip(),
                    account_hint=hint,
                    note=note.strip(),
                    session_fingerprint=fp,
                    created_at=now,
                    last_used_at=now,
                    order=next_order,
                )
                self.profiles.append(profile)

            snap_dir = self.paths.profiles_dir / profile.profile_id
            self._write_snapshot_from_live(snap_dir, reg_data)
            self.active_profile_id = profile.profile_id
            self.save_store()
            return profile
        finally:
            if was_running and restart_if_running and exe is not None:
                launch_battlenet(exe)

    def sync_active_profile_from_live(self) -> bool:
        """Refresh the currently active saved profile snapshot from live files/registry."""
        profile = self.get_active_profile()
        if profile is None:
            return False
        reg_data = self._export_reg()
        if not reg_data.get("UnifiedAuth") and not reg_data.get("Identity"):
            return False
        snap_dir = self.paths.profiles_dir / profile.profile_id
        self._write_snapshot_from_live(snap_dir, reg_data)
        profile.session_fingerprint = compute_session_fingerprint(reg_data)
        profile.last_used_at = datetime.now().isoformat(timespec="seconds")
        hint, _ = self.read_live_account_hint()
        if hint:
            profile.account_hint = hint
        self.save_store()
        return True

    def prepare_new_account_login(self, force_close_games: bool = False) -> None:
        """Backup active session if applicable, clear auth state, and launch clean Battle.net."""
        exe = self.resolve_battlenet_exe()
        if exe is None:
            raise FileNotFoundError("未找到 Battle.net.exe，请在设置中手动指定战网路径。")

        if force_close_games:
            games = list_running_blizzard_games()
            if games:
                close_running_games(games)

        self._ensure_battlenet_stopped()

        if self.settings.auto_sync_before_switch and self.active_profile_id:
            self.sync_active_profile_from_live()

        self._write_snapshot_from_live(self.paths.backup_dir / "last_before_action")

        self._clear_reg()
        self._remove_path_with_retry(self.paths.browser_common_dir)
        self._remove_path_with_retry(self.paths.local_prefs_file)
        self._remove_path_with_retry(self.paths.cached_data_db)

        live_cfg = self._read_json_safe(self.paths.bnet_config_file)
        fresh_cfg = sanitize_bnet_config_for_fresh_login(live_cfg)
        self.paths.appdata_bnet.mkdir(parents=True, exist_ok=True)
        self.paths.bnet_config_file.write_text(
            json.dumps(fresh_cfg, indent=4, ensure_ascii=False), encoding="utf-8"
        )

        self.active_profile_id = None
        self.save_store()
        launch_battlenet(exe)

    def switch_to_profile(self, profile_id: str, force_close_games: bool = False) -> AccountProfile:
        """Switch Battle.net session to the target profile and relaunch Battle.net."""
        target = self.get_profile(profile_id)
        if target is None:
            raise KeyError(f"未找到账号配置: {profile_id}")

        snap_dir = self.paths.profiles_dir / target.profile_id
        reg_file = snap_dir / "registry.json"
        if not reg_file.exists():
            raise FileNotFoundError(f"账号 [{target.display_title}] 的快照数据缺失，请重新捕获。")

        exe = self.resolve_battlenet_exe()
        if exe is None:
            raise FileNotFoundError("未找到 Battle.net.exe，请在设置中手动指定战网路径。")

        if force_close_games:
            games = list_running_blizzard_games()
            if games:
                close_running_games(games)

        self._ensure_battlenet_stopped()

        # Backup current state before switching
        rollback_dir = self.paths.backup_dir / "last_before_switch"
        self._write_snapshot_from_live(rollback_dir)

        if (
            self.settings.auto_sync_before_switch
            and self.active_profile_id
            and self.active_profile_id != target.profile_id
        ):
            self.sync_active_profile_from_live()

        try:
            self._restore_snapshot_to_live(snap_dir)
        except Exception as exc:
            # Roll back on restore error so user doesn't lose active state
            try:
                self._restore_snapshot_to_live(rollback_dir)
            except OSError as rb_exc:
                raise RuntimeError(
                    f"切换快照失败 ({exc})，且回滚原状态时出错 ({rb_exc})"
                ) from exc
            raise RuntimeError(f"切换快照失败，已尝试恢复原状态: {exc}") from exc

        target.last_used_at = datetime.now().isoformat(timespec="seconds")
        self.active_profile_id = target.profile_id
        self.save_store()
        launch_battlenet(exe)
        return target

    def update_profile_metadata(
        self, profile_id: str, alias: str, battletag: str = "", note: str = ""
    ) -> AccountProfile:
        profile = self.get_profile(profile_id)
        if profile is None:
            raise KeyError(f"未找到账号配置: {profile_id}")
        if alias.strip():
            profile.alias = alias.strip()
        profile.battletag = battletag.strip()
        profile.note = note.strip()
        self.save_store()
        return profile

    def move_profile(self, profile_id: str, delta: int) -> None:
        idx = next((i for i, p in enumerate(self.profiles) if p.profile_id == profile_id), -1)
        if idx < 0:
            return
        new_idx = max(0, min(len(self.profiles) - 1, idx + delta))
        if new_idx == idx:
            return
        item = self.profiles.pop(idx)
        self.profiles.insert(new_idx, item)
        for i, p in enumerate(self.profiles):
            p.order = i
        self.save_store()

    def delete_profile(self, profile_id: str) -> None:
        self.profiles = [p for p in self.profiles if p.profile_id != profile_id]
        if self.active_profile_id == profile_id:
            self.active_profile_id = None
        for i, p in enumerate(self.profiles):
            p.order = i
        snap_dir = self.paths.profiles_dir / profile_id
        if snap_dir.exists():
            shutil.rmtree(snap_dir, ignore_errors=True)
        self.save_store()

    def _ensure_battlenet_stopped(self) -> None:
        lock_file = self.paths.browser_common_dir / "LOCK"
        ok = stop_battlenet(lock_file=lock_file, timeout_sec=8.0)
        if not ok:
            raise RuntimeError("无法关闭正在运行的战网进程，请手动退出战网后重试。")

    def _write_snapshot_from_live(
        self, snap_dir: Path, reg_data: dict[str, Any] | None = None
    ) -> None:
        staging = snap_dir.parent / f".{snap_dir.name}.tmp"
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)

        data = reg_data if reg_data is not None else self._export_reg()
        if reg_data is None:
            (staging / "registry.json").write_text(
                json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        else:
            (staging / "registry.json").write_text(
                json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
            )

        if self.paths.bnet_config_file.is_file():
            shutil.copy2(self.paths.bnet_config_file, staging / "Battle.net.config")
        if self.paths.local_prefs_file.is_file():
            shutil.copy2(self.paths.local_prefs_file, staging / "LocalPrefs.json")
        if self.paths.cached_data_db.is_file():
            shutil.copy2(self.paths.cached_data_db, staging / "CachedData.db")
        if self.paths.browser_common_dir.is_dir():
            self._copy_tree_resilient(self.paths.browser_common_dir, staging / "browser_common")

        if snap_dir.exists():
            shutil.rmtree(snap_dir)
        staging.replace(snap_dir)

    def _restore_snapshot_to_live(self, snap_dir: Path) -> None:
        reg_file = snap_dir / "registry.json"
        if reg_file.is_file():
            reg_data = load_registry_snapshot(reg_file)
            self._import_reg(reg_data)

        live_cfg = self._read_json_safe(self.paths.bnet_config_file)
        snap_cfg = self._read_json_safe(snap_dir / "Battle.net.config")
        if snap_cfg is not None:
            merged_cfg = merge_bnet_config_for_restore(snap_cfg, live_cfg)
            self.paths.appdata_bnet.mkdir(parents=True, exist_ok=True)
            self.paths.bnet_config_file.write_text(
                json.dumps(merged_cfg, indent=4, ensure_ascii=False), encoding="utf-8"
            )

        self.paths.browser_caches_dir.mkdir(parents=True, exist_ok=True)
        self._remove_path_with_retry(self.paths.browser_common_dir)
        snap_common = snap_dir / "browser_common"
        if snap_common.is_dir():
            self._copy_tree_resilient(snap_common, self.paths.browser_common_dir)

        snap_prefs = snap_dir / "LocalPrefs.json"
        if snap_prefs.is_file():
            shutil.copy2(snap_prefs, self.paths.local_prefs_file)
        else:
            self._remove_path_with_retry(self.paths.local_prefs_file)

        snap_db = snap_dir / "CachedData.db"
        if snap_db.is_file():
            self.paths.localappdata_bnet.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap_db, self.paths.cached_data_db)
        else:
            self._remove_path_with_retry(self.paths.cached_data_db)

    @staticmethod
    def _copy_tree_resilient(src: Path, dst: Path) -> None:
        def _ignore(_directory: str, names: list[str]) -> set[str]:
            # Chromium LOCK file is recreated automatically and may linger briefly
            return {"LOCK"} if "LOCK" in names else set()

        for attempt in range(5):
            try:
                shutil.copytree(src, dst, ignore=_ignore, dirs_exist_ok=True)
                return
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(0.2)

    @staticmethod
    def _remove_path_with_retry(path: Path) -> None:
        if not path.exists():
            return
        for attempt in range(6):
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
                return
            except OSError:
                if attempt == 5:
                    raise
                time.sleep(0.2)

    @staticmethod
    def _read_json_safe(path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None


__all__ = [
    "ProfileManager",
    "extract_primary_account_entry",
    "mask_account_name",
    "merge_bnet_config_for_restore",
    "sanitize_bnet_config_for_fresh_login",
    "save_registry_snapshot",
]
