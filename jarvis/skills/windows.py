"""Manage the current window: minimize, maximize, snap, move, close."""
from __future__ import annotations

import time

import keyboard
import win32con
import win32gui

from ..tools import Param, tool
from .winutil import close_window, focus_window, foreground_window

ACTIONS = ["minimize", "maximize", "restore", "snap_left", "snap_right", "next_monitor", "close", "show_desktop"]


@tool("window_action", "Do something to the current window: minimize, maximize, restore, snap_left, "
      "snap_right, next_monitor (move to other screen), close, show_desktop.", ui=True,
      action=Param("string", "What to do", enum=ACTIONS))
def window_action(action: str) -> str:
    if action == "show_desktop":
        keyboard.send("windows+d")
        return "Showing the desktop."
    hwnd = foreground_window()
    title = win32gui.GetWindowText(hwnd)[:50] or "the window"
    if action == "minimize":
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
    elif action == "maximize":
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
    elif action == "restore":
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    elif action == "close":
        close_window(hwnd)
    else:
        focus_window(hwnd)
        keys = {"snap_left": "windows+left", "snap_right": "windows+right",
                "next_monitor": "windows+shift+right"}[action]
        keyboard.send(keys)
        time.sleep(0.2)
        if action.startswith("snap"):
            keyboard.send("esc")  # dismiss Snap Assist's "pick the other window" view
    return f"{action.replace('_', ' ').capitalize()}: {title}."
