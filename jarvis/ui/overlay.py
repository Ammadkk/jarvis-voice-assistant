"""Small always-on-top status window with a text box. All tkinter calls stay on the main thread."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox
from typing import Callable

from ..core import ctx

COLORS = {
    "idle": "#6b7280", "listening": "#ef4444", "transcribing": "#f59e0b", "thinking": "#3b82f6",
    "acting": "#8b5cf6", "speaking": "#10b981", "error": "#dc2626",
}
BG, FG, MUTED, FIELD = "#111827", "#f9fafb", "#9ca3af", "#1f2937"


class Overlay:
    def __init__(self, name: str, hint: str, on_submit: Callable[[str], None], on_quit: Callable[[], None]):
        self.on_submit = on_submit
        self.on_quit = on_quit
        self._q: queue.Queue = queue.Queue()
        root = self.root = tk.Tk()
        root.title(name)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.95)
        root.configure(bg=BG)
        w, h = 380, 132
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{w}x{h}+{sw - w - 16}+{sh - h - 64}")

        top = tk.Frame(root, bg=BG)
        top.pack(fill="x", padx=10, pady=(8, 2))
        self.dot = tk.Canvas(top, width=12, height=12, bg=BG, highlightthickness=0)
        self._dot = self.dot.create_oval(1, 1, 11, 11, fill=COLORS["idle"], outline="")
        self.dot.pack(side="left")
        self.status = tk.Label(top, text=f"{name} · idle", bg=BG, fg=FG, font=("Segoe UI Semibold", 10))
        self.status.pack(side="left", padx=6)
        close = tk.Label(top, text="✕", bg=BG, fg=MUTED, cursor="hand2", font=("Segoe UI", 10))
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.on_quit())
        mini = tk.Label(top, text="—", bg=BG, fg=MUTED, cursor="hand2", font=("Segoe UI", 10))
        mini.pack(side="right", padx=8)
        mini.bind("<Button-1>", lambda e: self._toggle_compact())

        self.body = tk.Label(root, text=hint, bg=BG, fg=MUTED, justify="left", anchor="nw",
                             wraplength=w - 24, font=("Segoe UI", 9))
        self.body.pack(fill="both", expand=True, padx=12)
        self.entry = tk.Entry(root, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 10))
        self.entry.pack(fill="x", padx=10, pady=(2, 10), ipady=4)
        self.entry.bind("<Return>", self._submit)
        self.entry.bind("<Escape>", lambda e: self.entry.delete(0, "end"))
        self._compact = False
        self._full_geometry = None

        for widget in (top, self.status, self.body):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._drag)
        root.after(50, self._pump)
        root.after(300, self._track_focus)

    # --- thread-safe API ------------------------------------------------------------------
    def set_status(self, state: str, detail: str = "") -> None:
        self._q.put(("status", state, detail))

    def show(self, text: str, muted: bool = False) -> None:
        self._q.put(("show", text, muted))

    def focus_input(self) -> None:
        self._q.put(("focus",))

    def ask(self, question: str, timeout: float = 60) -> bool:
        done, box = threading.Event(), {"answer": False}
        self._q.put(("ask", question, done, box))
        done.wait(timeout)
        return box["answer"]

    def close(self) -> None:
        self._q.put(("quit",))

    # --- main-thread internals -----------------------------------------------------------
    def _pump(self) -> None:
        try:
            while True:
                item = self._q.get_nowait()
                kind = item[0]
                if kind == "status":
                    _, state, detail = item
                    self.dot.itemconfig(self._dot, fill=COLORS.get(state.split()[0], COLORS["thinking"]))
                    self.status.config(text=f"{self.root.title()} · {state}" + (f" · {detail}" if detail else ""))
                elif kind == "show":
                    _, text, muted = item
                    self.body.config(text=text[:400], fg=MUTED if muted else FG)
                elif kind == "focus":
                    self._grab_focus()
                elif kind == "ask":
                    _, question, done, box = item
                    self.root.attributes("-topmost", True)
                    box["answer"] = messagebox.askyesno("Jarvis needs your OK", question, parent=self.root)
                    done.set()
                elif kind == "quit":
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(50, self._pump)

    def _track_focus(self) -> None:
        """Remember the last window the user worked in, so actions go there, not to this overlay."""
        try:
            import win32gui
            import win32process

            hwnd = win32gui.GetForegroundWindow()
            if hwnd:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid != ctx.pid and win32gui.GetWindowText(hwnd):
                    ctx.target_hwnd = hwnd
        except Exception:
            pass
        self.root.after(300, self._track_focus)

    def _grab_focus(self) -> None:
        if self._compact:
            self._toggle_compact()
        self.root.deiconify()
        self.root.lift()
        try:
            import win32api
            import win32con
            import win32gui

            hwnd = win32gui.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
            win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        self.root.focus_force()
        self.entry.focus_set()

    def _submit(self, _event=None) -> None:
        text = self.entry.get().strip()
        self.entry.delete(0, "end")
        if text:
            self.on_submit(text)

    def _toggle_compact(self) -> None:
        if self._compact:
            self.root.geometry(self._full_geometry)
            self.body.pack(fill="both", expand=True, padx=12)
            self.entry.pack(fill="x", padx=10, pady=(2, 10), ipady=4)
        else:
            self._full_geometry = self.root.geometry()
            self.body.pack_forget()
            self.entry.pack_forget()
            x, y = self.root.winfo_x(), self.root.winfo_y()
            self.root.geometry(f"380x30+{x}+{y + 102}")
        self._compact = not self._compact

    def _start_drag(self, event) -> None:
        self._drag_off = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _drag(self, event) -> None:
        dx, dy = self._drag_off
        self.root.geometry(f"+{event.x_root - dx}+{event.y_root - dy}")

    def mainloop(self) -> None:
        self.root.mainloop()
