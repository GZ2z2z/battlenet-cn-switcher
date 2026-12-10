from __future__ import annotations

import os
import string
import sys
import winreg
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BattleNetPaths:
    """Resolved paths for Battle.net client data and switcher storage."""

    appdata_bnet: Path
    localappdata_bnet: Path
    bnet_config_file: Path
    browser_caches_dir: Path
    browser_common_dir: Path
    local_prefs_file: Path
    cached_data_db: Path
    project_root: Path
    data_dir: Path
    profiles_dir: Path
    backup_dir: Path
    index_file: Path


def get_project_root() -> Path:
    """Return portable root directory (exe dir when frozen, project root from source)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resolve_paths(data_dir: Path | None = None) -> BattleNetPaths:
    """Resolve Windows AppData paths for Battle.net and local switcher storage."""
    appdata = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    localappdata = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))

    appdata_bnet = appdata / "Battle.net"
    localappdata_bnet = localappdata / "Battle.net"
    browser_caches_dir = localappdata_bnet / "BrowserCaches"

    project_root = get_project_root()
    resolved_data = data_dir if data_dir is not None else (project_root / "data")

    return BattleNetPaths(
        appdata_bnet=appdata_bnet,
        localappdata_bnet=localappdata_bnet,
        bnet_config_file=appdata_bnet / "Battle.net.config",
        browser_caches_dir=browser_caches_dir,
        browser_common_dir=browser_caches_dir / "common",
        local_prefs_file=browser_caches_dir / "LocalPrefs.json",
        cached_data_db=localappdata_bnet / "CachedData.db",
        project_root=project_root,
        data_dir=resolved_data,
        profiles_dir=resolved_data / "profiles",
        backup_dir=resolved_data / "backup",
        index_file=resolved_data / "store.json",
    )


def find_battlenet_exe(configured_path: str = "") -> Path | None:
    """Locate Battle.net.exe across configured path, registry, and all local drives."""
    if configured_path:
        p = Path(configured_path)
        if p.is_file():
            return p

    reg_candidates = [
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\WOW6432Node\Blizzard Entertainment\Battle.net\Capabilities",
            "ApplicationIcon",
        ),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Blizzard Entertainment\Battle.net\Capabilities",
            "ApplicationIcon",
        ),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Battle.net",
            "DisplayIcon",
        ),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Battle.net",
            "DisplayIcon",
        ),
        (winreg.HKEY_CLASSES_ROOT, r"battlenet\DefaultIcon", ""),
    ]
    for hive, subkey, value_name in reg_candidates:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                raw, _ = winreg.QueryValueEx(key, value_name)
                if isinstance(raw, str):
                    cleaned = raw.split(",")[0].strip().strip('"')
                    candidate = Path(cleaned)
                    if candidate.is_file() and candidate.name.lower() in {
                        "battle.net.exe",
                        "battle.net launcher.exe",
                    }:
                        return candidate
        except OSError:
            pass

    common_relatives = (
        Path("Program Files (x86)") / "Battle.net" / "Battle.net.exe",
        Path("Program Files") / "Battle.net" / "Battle.net.exe",
        Path("Battle.net") / "Battle.net.exe",
        Path("Games") / "Battle.net" / "Battle.net.exe",
        Path("Blizzard") / "Battle.net" / "Battle.net.exe",
    )
    for letter in string.ascii_uppercase:
        drive = Path(f"{letter}:\\")
        if not drive.exists():
            continue
        for rel in common_relatives:
            candidate = drive / rel
            if candidate.is_file():
                return candidate
    return None
