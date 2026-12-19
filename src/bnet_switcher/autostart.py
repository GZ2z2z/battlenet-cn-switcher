from __future__ import annotations

import ctypes
import subprocess
import sys
import winreg
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from bnet_switcher.battlenet_paths import find_battlenet_exe, get_project_root, resolve_paths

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


def _set_file_readonly(path: Path, readonly: bool) -> None:
    if not path.exists():
        return
    file_attribute_readonly = 0x1
    attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
    if attrs == -1:
        return
    new_attrs = (attrs | file_attribute_readonly) if readonly else (attrs & ~file_attribute_readonly)
    ctypes.windll.kernel32.SetFileAttributesW(str(path), new_attrs)


def _ensure_local_icon_file(configured_bnet_exe: str = "") -> Path | None:
    """Create a local .ico under data/ so the shortcut never points IconLocation to Battle.net.exe."""
    paths = resolve_paths()
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    ico_path = paths.data_dir / "switcher.ico"
    if ico_path.is_file():
        return ico_path

    try:
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication

        from bnet_switcher.ui.theme import create_app_icon

        bnet_exe = find_battlenet_exe(configured_bnet_exe)
        if bnet_exe and bnet_exe.is_file():
            large = ctypes.c_void_p()
            count = ctypes.windll.shell32.ExtractIconExW(
                str(bnet_exe), 0, ctypes.byref(large), None, 1
            )
            if count > 0 and large.value:
                try:
                    img = QImage.fromHICON(large.value)
                    if not img.isNull() and img.save(str(ico_path), "ICO"):
                        return ico_path
                finally:
                    ctypes.windll.user32.DestroyIcon(large)

        if QApplication.instance() is not None:
            create_app_icon(128).pixmap(128, 128).save(str(ico_path), "ICO")
            if ico_path.is_file():
                return ico_path
    except Exception:  # noqa: BLE001
        return None
    return None


SHORTCUT_NAME = "暴雪战网(多用户切换).lnk"


def _get_known_folder_path(folder_name: str) -> Path | None:
    ps = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        f'Write-Output ([Environment]::GetFolderPath("{folder_name}"))'
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            text=True,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).strip()
        return Path(out) if out else None
    except (OSError, subprocess.SubprocessError):
        return None


def _get_shortcut_candidates() -> list[tuple[str, Path]]:
    """Return existing/target (label, lnk_path) entries for Desktop and Start Menu."""
    items: list[tuple[str, Path]] = []
    desktop = _get_known_folder_path("Desktop")
    if desktop is not None:
        items.append(("desktop", desktop / SHORTCUT_NAME))
    programs = _get_known_folder_path("Programs")
    if programs is not None:
        items.append(("start_menu", programs / SHORTCUT_NAME))
    return items


def _read_shortcut_target(lnk_path: Path) -> tuple[str, str, bool]:
    """Return (target_path, arguments, is_readonly) for an existing .lnk file."""
    if not lnk_path.is_file():
        return "", "", False
    escaped = str(lnk_path).replace("'", "''")
    ps = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        f"$p = '{escaped}'; "
        "$it = Get-Item -LiteralPath $p -Force; "
        "$sc = (New-Object -ComObject WScript.Shell).CreateShortcut($p); "
        'Write-Output ($sc.TargetPath + "`t" + $sc.Arguments + "`t" + $it.IsReadOnly)'
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            text=True,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "", "", False
    parts = out.split("\t")
    if len(parts) < 3:
        return "", "", False
    return parts[0].strip(), parts[1].strip(), parts[2].strip().lower() == "true"


def _write_protected_shortcut(
    lnk_path: Path,
    target: Path,
    args: str,
    work_dir: Path,
    icon_loc: str,
) -> Path:
    """Recreate a clean .lnk file (wiping any stale LinkInfo) and mark it Read-Only."""
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    escaped_lnk = str(lnk_path).replace("'", "''")
    escaped_target = str(target).replace('"', "")
    escaped_args = args.replace('"', '\\"')
    escaped_wd = str(work_dir).replace('"', "")
    escaped_icon = icon_loc.replace('"', "")
    ps_script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        f"$lnk = '{escaped_lnk}'; "
        "if (Test-Path -LiteralPath $lnk) { "
        "(Get-Item -LiteralPath $lnk -Force).IsReadOnly = $false; "
        "Remove-Item -LiteralPath $lnk -Force }; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($lnk); "
        f'$sc.TargetPath = "{escaped_target}"; '
        f'$sc.Arguments = "{escaped_args}"; '
        f'$sc.WorkingDirectory = "{escaped_wd}"; '
        f'$sc.IconLocation = "{escaped_icon}"; '
        "$sc.Save(); "
        "Write-Output $lnk"
    )
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", ps_script],
        text=True,
        encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    created = Path(out.strip())
    # Mark shortcut Read-Only so external shortcut-repair tools cannot rewrite TargetPath
    _set_file_readonly(created, True)
    return created


def create_desktop_shortcut(configured_bnet_exe: str = "") -> Path:
    """Create a protected Desktop shortcut and keep any Start Menu copy clean too."""
    root = get_project_root()
    target, args = get_launcher_target(minimized=True)
    local_ico = _ensure_local_icon_file(configured_bnet_exe)
    icon_loc = f"{local_ico},0" if local_ico else f"{target},0"

    desktop = _get_known_folder_path("Desktop")
    if desktop is None:
        raise OSError("无法获取桌面目录路径")

    desktop_lnk = _write_protected_shortcut(desktop / SHORTCUT_NAME, target, args, root, icon_loc)

    programs = _get_known_folder_path("Programs")
    if programs is not None:
        start_lnk = programs / SHORTCUT_NAME
        if start_lnk.exists():
            _write_protected_shortcut(start_lnk, target, args, root, icon_loc)

    return desktop_lnk


def is_shortcut_hijacked(
    current_target: str,
    current_args: str,
    is_readonly: bool,
    expected_target: Path,
    expected_args: str,
) -> bool:
    """Return True if a shortcut's target/args drifted or lost Read-Only protection."""
    if not current_target:
        return True
    try:
        target_matches = Path(current_target).resolve() == expected_target.resolve()
    except OSError:
        target_matches = Path(current_target).name.lower() == expected_target.name.lower()
    return (
        not target_matches
        or current_args.strip() != expected_args.strip()
        or not is_readonly
    )


def repair_desktop_shortcut_if_hijacked(configured_bnet_exe: str = "") -> bool:
    """Restore Desktop & Start Menu shortcuts if an external tool rewrote them."""
    root = get_project_root()
    expected_target, expected_args = get_launcher_target(minimized=True)
    repaired = False
    icon_loc: str | None = None

    for _label, lnk_path in _get_shortcut_candidates():
        if not lnk_path.is_file():
            continue
        cur_target, cur_args, is_ro = _read_shortcut_target(lnk_path)
        if is_shortcut_hijacked(cur_target, cur_args, is_ro, expected_target, expected_args):
            if icon_loc is None:
                local_ico = _ensure_local_icon_file(configured_bnet_exe)
                icon_loc = f"{local_ico},0" if local_ico else f"{expected_target},0"
            _write_protected_shortcut(lnk_path, expected_target, expected_args, root, icon_loc)
            repaired = True
    return repaired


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
