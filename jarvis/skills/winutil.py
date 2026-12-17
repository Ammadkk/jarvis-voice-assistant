"""Low-level window helpers (pywin32)."""
from __future__ import annotations

import ctypes
import time
from dataclasses import dataclass

import psutil
import win32api
import win32con
import win32gui
import win32process

from ..core import ctx

_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


@dataclass
class Window:
    hwnd: int
    title: str
    pid: int
    exe: str  # lower-case, without .exe


def _exe_name(pid: int) -> str:
    try:
        return psutil.Process(pid).name().lower().removesuffix(".exe")
    except (psutil.Error, OSError):
        return ""


def list_windows() -> list[Window]:
    """Visible, titled, top-level application windows (not ours, not the shell)."""
    found: list[Window] = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd)
        if not title or win32gui.GetClassName(hwnd) in _SHELL_CLASSES:
            return True
        if win32gui.GetWindow(hwnd, win32con.GW_OWNER):
            return True
        # Skip cloaked windows (suspended UWP apps, other virtual desktops)
        cloaked = ctypes.c_int(0)
        try:
            ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        except Exception:
            pass
        if cloaked.value:
            return True
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid == ctx.pid:
            return True
        found.append(Window(hwnd, title, pid, _exe_name(pid)))
        return True

    win32gui.EnumWindows(cb, None)
    return found


def foreground_window() -> int:
    """The window the user is working in (ignoring Jarvis' own overlay)."""
    hwnd = win32gui.GetForegroundWindow()
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    if pid == ctx.pid and ctx.target_hwnd and win32gui.IsWindow(ctx.target_hwnd):
        return ctx.target_hwnd
    return hwnd


def focus_window(hwnd: int) -> None:
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        # Windows only lets the foreground process change focus; a tap of Alt unlocks it.
        win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
        win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
    ctx.target_hwnd = hwnd
    time.sleep(0.1)


def close_window(hwnd: int) -> None:
    """Polite close (like clicking X): apps can still ask to save."""
    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    return win32gui.GetWindowRect(hwnd)


def monitor_rect_for(hwnd: int) -> tuple[int, int, int, int]:
    mon = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
    return win32api.GetMonitorInfo(mon)["Monitor"]


def tap_key(vk: int) -> None:
    win32api.keybd_event(vk, 0, 0, 0)
    win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)
