"""Put a window in FRONT of everything, where the user can see it.

Windows refuses `SetForegroundWindow` from a background process and then only flashes the window's taskbar button (the orange blinking the user saw
instead of the app). The ways around it, in order: restore a minimised window, tap the Alt key (it lifts the foreground lock for this process), attach
to the foreground window's input thread, call SetForegroundWindow, and, if it still is not in front, make it topmost for an instant. Returns True only
when the window really is the foreground window afterwards.
"""
from __future__ import annotations

import ctypes
import platform
import time

_SW_RESTORE, _SW_SHOW = 9, 5
_VK_MENU, _KEYEVENTF_KEYUP = 0x12, 0x0002
_HWND_TOPMOST, _HWND_NOTOPMOST, _FLAGS = -1, -2, 0x0001 | 0x0002 | 0x0040      # NOSIZE | NOMOVE | SHOWWINDOW


def is_front(hwnd: int) -> bool:
    try:
        return int(ctypes.windll.user32.GetForegroundWindow()) == int(hwnd)
    except Exception:  # noqa: BLE001
        return False


def _tap_alt() -> None:
    """Send a synthetic Alt key press/release via SendInput to lift the foreground lock."""
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("ki", KEYBDINPUT), ("_pad", ctypes.c_ubyte * 8)]

    inputs = (INPUT * 2)(
        INPUT(type=1, ki=KEYBDINPUT(wVk=_VK_MENU, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)),
        INPUT(type=1, ki=KEYBDINPUT(wVk=_VK_MENU, wScan=0, dwFlags=_KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)),
    )
    ctypes.windll.user32.SendInput(2, inputs, ctypes.sizeof(INPUT))


def bring_to_front(hwnd: int | None) -> bool:
    if not hwnd or platform.system() != "Windows":
        return False
    hwnd = int(hwnd)
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    try:
        from ctypes import wintypes

        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        if not user32.IsWindow(hwnd):
            return False

        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 0)
        user32.AllowSetForegroundWindow(-1)
        user32.ShowWindow(hwnd, _SW_RESTORE if user32.IsIconic(hwnd) else _SW_SHOW)
        if is_front(hwnd):
            return True
        current = kernel32.GetCurrentThreadId()
        front = user32.GetForegroundWindow()
        front_tid = user32.GetWindowThreadProcessId(front, ctypes.byref(wintypes.DWORD())) if front else 0
        target_tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wintypes.DWORD()))
        attached_front = bool(front_tid and front_tid != current and user32.AttachThreadInput(current, front_tid, True))
        attached_target = bool(target_tid and target_tid != current and target_tid != front_tid and user32.AttachThreadInput(current, target_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached_target:
                user32.AttachThreadInput(current, target_tid, False)
            if attached_front:
                user32.AttachThreadInput(current, front_tid, False)
        if not is_front(hwnd):
            _tap_alt()
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        if not is_front(hwnd):
            user32.SwitchToThisWindow(hwnd, True)
            time.sleep(0.03)
        if not is_front(hwnd):                                    # last resort: topmost for a moment, then back to normal
            user32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, _FLAGS)
            time.sleep(0.05)
            user32.SetWindowPos(hwnd, wintypes.HWND(-2), 0, 0, 0, 0, _FLAGS)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        time.sleep(0.05)
        return is_front(hwnd)
    except Exception:  # noqa: BLE001 - showing a window is a courtesy; the command itself already succeeded
        return False
