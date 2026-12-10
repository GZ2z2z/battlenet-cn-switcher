from __future__ import annotations

import ctypes
import ctypes.wintypes as w
from collections.abc import Callable
from dataclasses import dataclass

_kernel32 = ctypes.windll.kernel32
_user32 = ctypes.windll.user32
_dwmapi = ctypes.windll.dwmapi

_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_HWND_TOP = 0
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_GW_HWNDPREV = 3
_WS_EX_TOPMOST = 0x00000008
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010

_SYNCHRONIZE = 0x00100000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_WAIT_OBJECT_0 = 0x00000000
_INFINITE = 0xFFFFFFFF

EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MOVESIZESTART = 0x000A
EVENT_SYSTEM_MOVESIZEEND = 0x000B
EVENT_SYSTEM_MINIMIZESTART = 0x0016
EVENT_SYSTEM_MINIMIZEEND = 0x0017
EVENT_OBJECT_DESTROY = 0x8001
EVENT_OBJECT_SHOW = 0x8002
EVENT_OBJECT_HIDE = 0x8003
EVENT_OBJECT_LOCATIONCHANGE = 0x800B

_OBJID_WINDOW = 0
_CHILDID_SELF = 0
_WINEVENT_OUTOFCONTEXT = 0x0000
_WINEVENT_SKIPOWNPROCESS = 0x0002
_WM_QUIT = 0x0012

_WINEVENTPROC = ctypes.WINFUNCTYPE(
    None,
    w.HANDLE,
    w.DWORD,
    w.HWND,
    w.LONG,
    w.LONG,
    w.DWORD,
    w.DWORD,
)


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", w.DWORD),
        ("cntUsage", w.DWORD),
        ("th32ProcessID", w.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", w.DWORD),
        ("cntThreads", w.DWORD),
        ("th32ParentProcessID", w.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", w.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


@dataclass(frozen=True)
class BattleNetWindowState:
    """Snapshot of the Battle.net main window geometry and visibility."""

    hwnd: int
    left: int
    top: int
    right: int
    bottom: int
    dpi: int
    is_foreground: bool

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def scale(self) -> float:
        return max(1.0, self.dpi / 96.0)


def list_running_pids_by_exe(target_names_lower: set[str]) -> dict[str, list[int]]:
    """Enumerate running PIDs grouped by lowercase executable name via Toolhelp32."""
    snap = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snap == _INVALID_HANDLE_VALUE:
        return {}

    found: dict[str, list[int]] = {}
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if _kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                exe_lower = entry.szExeFile.lower()
                if exe_lower in target_names_lower:
                    found.setdefault(exe_lower, []).append(int(entry.th32ProcessID))
                if not _kernel32.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        _kernel32.CloseHandle(snap)
    return found


def list_battlenet_pids() -> set[int]:
    """Enumerate running Battle.net.exe PIDs via Toolhelp32 without spawning subprocesses."""
    return set(list_running_pids_by_exe({"battle.net.exe"}).get("battle.net.exe", []))


def get_process_exe_name(pid: int) -> str:
    """Return lowercase executable basename for a PID via QueryFullProcessImageNameW."""
    if pid <= 0:
        return ""
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ""
    try:
        size = w.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            full = buf.value
            idx = max(full.rfind("\\"), full.rfind("/"))
            return (full[idx + 1 :] if idx >= 0 else full).lower()
        return ""
    finally:
        _kernel32.CloseHandle(handle)


def wait_for_pids_exit(pids: set[int], stop_event: int | None = None) -> bool:
    """Block in kernel WaitForMultipleObjects until all given PIDs exit or stop_event signals.

    Returns True if all PIDs exited, False if interrupted by stop_event.
    """
    handles: list[int] = []
    try:
        for pid in sorted(pids):
            h = _kernel32.OpenProcess(_SYNCHRONIZE, False, int(pid))
            if h:
                handles.append(int(h))

        while handles:
            wait_list = list(handles)
            if stop_event:
                wait_list.append(int(stop_event))
            arr_type = w.HANDLE * len(wait_list)
            arr = arr_type(*wait_list)
            res = _kernel32.WaitForMultipleObjects(len(wait_list), arr, False, _INFINITE)
            idx = int(res) - _WAIT_OBJECT_0
            if idx < 0 or idx >= len(wait_list):
                return False
            if stop_event and idx == len(wait_list) - 1:
                return False
            # Remove the signaled process handle and keep waiting for remaining ones
            signaled_h = handles.pop(idx)
            _kernel32.CloseHandle(signaled_h)
        return True
    finally:
        for h in handles:
            _kernel32.CloseHandle(h)


def create_manual_reset_event() -> int:
    return int(_kernel32.CreateEventW(None, True, False, None))


def signal_and_close_event(event_handle: int | None) -> None:
    if event_handle:
        _kernel32.SetEvent(w.HANDLE(event_handle))
        _kernel32.CloseHandle(w.HANDLE(event_handle))


def signal_event(event_handle: int | None) -> None:
    if event_handle:
        _kernel32.SetEvent(w.HANDLE(event_handle))


def close_handle(handle: int | None) -> None:
    if handle:
        _kernel32.CloseHandle(w.HANDLE(handle))


class WinEventHookRunner:
    """OS interrupt-driven SetWinEventHook message pump (0% idle CPU, zero polling)."""

    def __init__(
        self,
        event_ranges: list[tuple[int, int]],
        on_event: Callable[[int, int], None],
    ) -> None:
        self._event_ranges = event_ranges
        self._on_event = on_event
        self._thread_id: int = 0
        self._hooks: list[int] = []
        self._cb_ref: object | None = None

    def run(self) -> None:
        """Install WinEvent hooks and block in GetMessageW until stop() is called."""
        self._thread_id = int(_kernel32.GetCurrentThreadId())

        def _proc(
            _hook: int,
            event: int,
            hwnd: int,
            id_object: int,
            id_child: int,
            _event_thread: int,
            _event_time: int,
        ) -> None:
            if id_object != _OBJID_WINDOW or id_child != _CHILDID_SELF:
                return
            self._on_event(int(event), int(hwnd or 0))

        self._cb_ref = _WINEVENTPROC(_proc)
        for ev_min, ev_max in self._event_ranges:
            hook = _user32.SetWinEventHook(
                ev_min,
                ev_max,
                0,
                self._cb_ref,
                0,
                0,
                _WINEVENT_OUTOFCONTEXT | _WINEVENT_SKIPOWNPROCESS,
            )
            if hook:
                self._hooks.append(int(hook))

        msg = w.MSG()
        try:
            while _user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hook in self._hooks:
                _user32.UnhookWinEvent(w.HANDLE(hook))
            self._hooks.clear()
            self._cb_ref = None

    def stop(self) -> None:
        if self._thread_id:
            _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)


def _get_window_bounds(hwnd: int) -> tuple[int, int, int, int] | None:
    rect = w.RECT()
    hr = _dwmapi.DwmGetWindowAttribute(
        w.HWND(hwnd),
        w.DWORD(_DWMWA_EXTENDED_FRAME_BOUNDS),
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    )
    if hr != 0 and not _user32.GetWindowRect(w.HWND(hwnd), ctypes.byref(rect)):
        return None
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def _get_window_dpi(hwnd: int) -> int:
    try:
        dpi = int(_user32.GetDpiForWindow(w.HWND(hwnd)))
        return dpi if dpi > 0 else 96
    except AttributeError:
        return 96


def find_battlenet_main_window() -> BattleNetWindowState | None:
    """Locate the visible, non-minimized Battle.net main window on the current desktop."""
    pids = list_battlenet_pids()
    if not pids:
        return None

    candidates: list[tuple[int, int, int, int, int, int]] = []
    enum_proc_type = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        pid = w.DWORD()
        _user32.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(pid))
        if pid.value not in pids:
            return True
        if not _user32.IsWindowVisible(w.HWND(hwnd)):
            return True
        if _user32.IsIconic(w.HWND(hwnd)):
            return True
        bounds = _get_window_bounds(hwnd)
        if bounds is None:
            return True
        left, top, right, bottom = bounds
        width, height = right - left, bottom - top
        if width >= 340 and height >= 340:
            candidates.append((width * height, hwnd, left, top, right, bottom))
        return True

    _user32.EnumWindows(enum_proc_type(_callback), 0)
    if not candidates:
        return None

    candidates.sort(reverse=True)
    _, hwnd, left, top, right, bottom = candidates[0]
    fg_hwnd = int(_user32.GetForegroundWindow() or 0)
    fg_pid = w.DWORD()
    if fg_hwnd:
        _user32.GetWindowThreadProcessId(w.HWND(fg_hwnd), ctypes.byref(fg_pid))
    is_fg = fg_hwnd == hwnd or fg_pid.value in pids

    return BattleNetWindowState(
        hwnd=hwnd,
        left=left,
        top=top,
        right=right,
        bottom=bottom,
        dpi=_get_window_dpi(hwnd),
        is_foreground=is_fg,
    )


def get_window_pid(hwnd: int) -> int:
    if not hwnd:
        return 0
    pid = w.DWORD()
    _user32.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def is_point_owned_by_windows(phys_x: int, phys_y: int, allowed_hwnds: set[int]) -> bool:
    """Return True if the top-most window at (phys_x, phys_y) belongs to allowed_hwnds."""
    pt = w.POINT(phys_x, phys_y)
    hit = int(_user32.WindowFromPoint(pt) or 0)
    if not hit:
        return False
    root = int(_user32.GetAncestor(w.HWND(hit), 2) or hit)  # GA_ROOT = 2
    return hit in allowed_hwnds or root in allowed_hwnds


def is_foreground_in_pids(allowed_pids: set[int]) -> bool:
    fg = int(_user32.GetForegroundWindow() or 0)
    if not fg:
        return False
    return get_window_pid(fg) in allowed_pids


def apply_non_activating_tool_style(hwnd: int) -> None:
    """Ensure overlay window never steals focus or shows in Alt-Tab."""
    ex_style = _user32.GetWindowLongW(w.HWND(hwnd), _GWL_EXSTYLE)
    _user32.SetWindowLongW(
        w.HWND(hwnd),
        _GWL_EXSTYLE,
        ex_style | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE,
    )


def resolve_z_insert_after(
    overlay_hwnd: int,
    target_hwnd: int,
    prev_hwnd: int,
    prev_is_topmost: bool,
    overlay_is_topmost: bool,
) -> tuple[bool, int | None]:
    """Compute (need_clear_topmost, hWndInsertAfter) so overlay sits just above target_hwnd."""
    if prev_hwnd == overlay_hwnd and not overlay_is_topmost:
        return False, None
    if prev_hwnd == 0 or prev_is_topmost:
        return overlay_is_topmost, _HWND_TOP
    return overlay_is_topmost, prev_hwnd


def _is_window_topmost(hwnd: int) -> bool:
    if not hwnd:
        return False
    ex_style = int(_user32.GetWindowLongW(w.HWND(hwnd), _GWL_EXSTYLE))
    return (ex_style & _WS_EX_TOPMOST) != 0


def place_window_above_target(
    overlay_hwnd: int, target_hwnd: int, phys_x: int, phys_y: int
) -> None:
    """Position overlay in physical coords immediately above target_hwnd in normal Z-order."""
    prev_hwnd = int(_user32.GetWindow(w.HWND(target_hwnd), _GW_HWNDPREV) or 0)
    clear_topmost, insert_after = resolve_z_insert_after(
        overlay_hwnd=overlay_hwnd,
        target_hwnd=target_hwnd,
        prev_hwnd=prev_hwnd,
        prev_is_topmost=_is_window_topmost(prev_hwnd),
        overlay_is_topmost=_is_window_topmost(overlay_hwnd),
    )
    if clear_topmost:
        _user32.SetWindowPos(
            w.HWND(overlay_hwnd),
            w.HWND(_HWND_NOTOPMOST),
            0,
            0,
            0,
            0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
        )

    flags = _SWP_NOSIZE | _SWP_NOACTIVATE
    if insert_after is None:
        flags |= _SWP_NOZORDER
        insert_hwnd = w.HWND(0)
    else:
        insert_hwnd = w.HWND(insert_after)

    _user32.SetWindowPos(
        w.HWND(overlay_hwnd),
        insert_hwnd,
        int(phys_x),
        int(phys_y),
        0,
        0,
        flags,
    )


def move_window_physical(hwnd: int, phys_x: int, phys_y: int, topmost: bool = True) -> None:
    """Move a window using exact physical screen coordinates without activating it."""
    insert_after = _HWND_TOPMOST if topmost else _HWND_NOTOPMOST
    _user32.SetWindowPos(
        w.HWND(hwnd),
        w.HWND(insert_after),
        int(phys_x),
        int(phys_y),
        0,
        0,
        _SWP_NOSIZE | _SWP_NOACTIVATE,
    )


def get_window_physical_pos(hwnd: int) -> tuple[int, int] | None:
    """Return physical (left, top) screen coordinates of a window via Win32 GetWindowRect."""
    rect = w.RECT()
    if not _user32.GetWindowRect(w.HWND(hwnd), ctypes.byref(rect)):
        return None
    return int(rect.left), int(rect.top)
