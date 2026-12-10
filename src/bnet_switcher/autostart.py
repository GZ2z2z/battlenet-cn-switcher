from __future__ import annotations

import subprocess
import sys
import winreg
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from bnet_switcher.battlenet_paths import find_battlenet_exe, get_project_root

if TYPE_CHECKING:
    from bnet_switcher.profile_manager import ProfileManager

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "BattleNetCnSwitcher"


@dataclass(frozen=True)
class AutoSetupReport:
    """Result summary produced by first-run automatic environment configuration."""

    performed: bool
    battlenet_exe: Path | None
    shortcut_path: Path | None
    has_live_session: bool


def get_launcher_target(minimized: bool = True) -> tuple[Path, str]:
    """Return (executable_path, arguments) suitable for both frozen .exe and source venv."""
    flag = "--minimized" if minimized else ""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve(), flag

    root = get_project_root()
    pythonw = root / ".venv" / "Scripts" / "pythonw.exe"
    if pythonw.is_file():
        args = f"-m bnet_switcher.main {flag}".strip()
        return pythonw, args

    gui_exe = root / ".venv" / "Scripts" / "bnet-switcher.exe"
    return gui_exe, flag


def get_startup_command() -> str:
    """Return the command line registered in HKCU Run for silent Battle.net watching."""
    root = get_project_root()
    watcher_exe = root / ".venv" / "Scripts" / "bnet-watcher.exe"
    if watcher_exe.is_file():
        return f'"{watcher_exe}"'
    pythonw = root / ".venv" / "Scripts" / "pythonw.exe"
    return f'"{pythonw}" -m bnet_switcher.watcher'


def is_autostart_enabled() -> bool:
    """Return True if Windows user-login autostart is enabled for the switcher."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return isinstance(val, str) and bool(val.strip())
    except FileNotFoundError:
        return False


def set_autostart_enabled(enabled: bool) -> None:
    """Enable or disable silent resident autostart at Windows login."""
    if enabled:
        cmd = get_startup_command()
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
        return

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, RUN_VALUE_NAME)
    except FileNotFoundError:
        pass


def create_desktop_shortcut(configured_bnet_exe: str = "") -> Path:
    """Create a user Desktop shortcut that launches switcher silently + Battle.net together."""
    root = get_project_root()
    target, args = get_launcher_target(minimized=True)

    bnet_exe = find_battlenet_exe(configured_bnet_exe)
    icon_loc = f"{bnet_exe},0" if bnet_exe else f"{target},0"

    ps_script = (
        '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; '
        '$ws = New-Object -ComObject WScript.Shell; '
        '$desktop = [Environment]::GetFolderPath("Desktop"); '
        '$lnk = Join-Path $desktop "暴雪战网(多用户切换).lnk"; '
        '$sc = $ws.CreateShortcut($lnk); '
        f'$sc.TargetPath = "{str(target).replace(chr(34), "")}"; '
        f'$sc.Arguments = "{args}"; '
        f'$sc.WorkingDirectory = "{str(root).replace(chr(34), "")}"; '
        f'$sc.IconLocation = "{icon_loc}"; '
        '$sc.Save(); '
        'Write-Output $lnk'
    )
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", ps_script],
        text=True,
        encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return Path(out.strip())


def run_first_time_auto_setup(
    manager: ProfileManager,
    force: bool = False,
) -> AutoSetupReport:
    """Auto-detect Battle.net, persist path, and create Desktop shortcut on a new PC."""
    if manager.settings.first_run_initialized and not force:
        return AutoSetupReport(
            performed=False,
            battlenet_exe=manager.resolve_battlenet_exe(),
            shortcut_path=None,
            has_live_session=manager.has_live_auth_session(),
        )

    bnet_exe = manager.resolve_battlenet_exe()
    if bnet_exe is not None:
        manager.settings.battlenet_exe_path = str(bnet_exe)

    shortcut: Path | None = None
    try:
        shortcut = create_desktop_shortcut(manager.settings.battlenet_exe_path)
    except (OSError, subprocess.SubprocessError):
        shortcut = None

    manager.settings.first_run_initialized = True
    manager.save_store()

    return AutoSetupReport(
        performed=True,
        battlenet_exe=bnet_exe,
        shortcut_path=shortcut,
        has_live_session=manager.has_live_auth_session(),
    )
