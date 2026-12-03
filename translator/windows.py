"""Win32 integration. No game process access or DLL injection."""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes


def prepare_dpi():
    if os.name == "nt":
        # Before QApplication, DXcam, or creation of any native window.
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def exclude_from_capture(hwnd: int) -> bool:
    if os.name != "nt":
        return False
    fn = ctypes.windll.user32.SetWindowDisplayAffinity
    fn.argtypes = [wintypes.HWND, wintypes.DWORD]
    fn.restype = wintypes.BOOL
    return bool(fn(hwnd, 0x11))


def primary_size():
    return (ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1))


def window_bounds(hwnd):
    """Visible frame bounds in physical screen coordinates, without DWM shadow."""
    user32 = ctypes.windll.user32
    if not user32.IsWindow(wintypes.HWND(hwnd)) or user32.IsIconic(wintypes.HWND(hwnd)):
        return None
    rect = wintypes.RECT()
    result = ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9,
                                                      ctypes.byref(rect), ctypes.sizeof(rect))
    if result != 0 and not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def find_source_window(region):
    """Find the first visible external top-level window covering the selection."""
    user32 = ctypes.windll.user32
    found = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    left, top, right, bottom = region

    @callback_type
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid():
            return True
        name = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, name, len(name))
        if name.value in {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}:
            return True
        bounds = window_bounds(hwnd)
        if bounds and bounds[0] <= left and bounds[1] <= top and bounds[2] >= right and bounds[3] >= bottom:
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(visit, 0)
    return found[0] if found else None


def register_hotkeys(bindings=None):
    if os.name != "nt":
        return []
    if bindings is None:
        from .shortcuts import DEFAULT_SHORTCUTS, windows_bindings

        bindings = windows_bindings(DEFAULT_SHORTCUTS)
    user32 = ctypes.windll.user32
    return [
        ident for ident, (modifiers, key) in bindings.items()
        if not user32.RegisterHotKey(None, ident, modifiers | 0x4000, key)
    ]


def unregister_hotkeys(identifiers=(800, 801, 802, 803)):
    if os.name == "nt":
        for ident in identifiers:
            ctypes.windll.user32.UnregisterHotKey(None, ident)
