"""Shared runtime context: how skills talk back to the user, confirm, and get aborted."""
from __future__ import annotations

import ctypes
import os
import threading
from typing import Callable


class AbortedError(Exception):
    """Raised when the user stops a task (abort hotkey or grabbing the mouse)."""


class SkillError(Exception):
    """A user-facing failure, e.g. 'I couldn't find an app called X'."""


def cursor_pos() -> tuple[int, int] | None:
    try:
        import win32api

        return win32api.GetCursorPos()
    except Exception:
        return None


def set_dpi_awareness() -> None:
    """Make screen/UIA/mouse coordinates agree on scaled displays."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_com_state = threading.local()


def ensure_com() -> None:
    """COM must be initialised once per thread before pywin32/pycaw/UIA calls."""
    if getattr(_com_state, "ready", False):
        return
    try:
        import pythoncom

        pythoncom.CoInitialize()
    except Exception:
        pass
    _com_state.ready = True


class Context:
    def __init__(self) -> None:
        self.config: dict = {}
        self.pid = os.getpid()
        # UI callbacks (replaced by the overlay in GUI mode)
        self.speak: Callable[[str], None] = lambda text: print(f"Jarvis: {text}")
        self.notify: Callable[[str], None] = lambda text: print(f"Jarvis: {text}")
        self.status: Callable[[str], None] = lambda state: None
        self.confirm: Callable[[str], bool] = self._console_confirm
        # Window the user was working in before talking to Jarvis
        self.target_hwnd: int | None = None
        # Last screenshot sent to a vision model: (origin_x, origin_y, scale)
        self.last_shot: tuple[int, int, float] | None = None
        # Last find_files results, for "open number 2"
        self.last_search: list[str] = []
        self.abort_event = threading.Event()
        self._mouse_anchor: tuple[int, int] | None = None

    @staticmethod
    def _console_confirm(question: str) -> bool:
        try:
            return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            return False

    # --- abort handling -------------------------------------------------
    def start_task(self, watch_mouse: bool = False) -> None:
        self.abort_event.clear()
        self._watch_mouse = watch_mouse
        self._mouse_anchor = None  # armed only once Jarvis starts driving the UI

    def end_task(self) -> None:
        self._watch_mouse = False
        self._mouse_anchor = None

    def anchor_mouse(self, ui_action: bool = False) -> None:
        """Called after each tool. From the first click/keypress on, moving the mouse = 'I'll take it from here'."""
        if getattr(self, "_watch_mouse", False) and (ui_action or self._mouse_anchor is not None):
            self._mouse_anchor = cursor_pos()

    def check_abort(self) -> None:
        if self.abort_event.is_set():
            raise AbortedError("Stopped.")
        if self._mouse_anchor is not None and self.config.get("safety", {}).get("abort_on_mouse_move", True):
            pos = cursor_pos()
            if pos and abs(pos[0] - self._mouse_anchor[0]) + abs(pos[1] - self._mouse_anchor[1]) > 150:
                self.abort_event.set()
                raise AbortedError("You moved the mouse, so I stopped.")


ctx = Context()
