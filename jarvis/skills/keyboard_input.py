"""Typing, key presses, clipboard."""
from __future__ import annotations

import time

import keyboard
import pyperclip

from ..core import SkillError
from ..tools import Param, tool

_KEY_NAMES = {
    "control": "ctrl", "ctl": "ctrl", "escape": "esc", "return": "enter", "windows key": "windows",
    "win": "windows", "window": "windows", "start": "windows", "del": "delete", "page up": "page up",
    "page down": "page down", "spacebar": "space", "option": "alt", "command": "ctrl", "cmd": "ctrl",
}


def normalize_keys(keys: str) -> str:
    """'control s' / 'ctrl plus shift plus t' / 'Ctrl+S' -> 'ctrl+s' / 'ctrl+shift+t'."""
    k = keys.lower().strip().removesuffix(" key").removesuffix(" keys")
    for word in (" plus ", " and ", "+", ","):
        k = k.replace(word, " + ")
    parts = [p.strip() for p in k.split("+") if p.strip()]
    if len(parts) == 1 and " " in parts[0] and parts[0] not in ("page up", "page down", "windows key", "caps lock",
                                                                "print screen", "scroll lock", "num lock"):
        parts = parts[0].split()  # "control s" -> ["control", "s"]
    return "+".join(_KEY_NAMES.get(p, p) for p in parts)


@tool("type_text", "Type text into the focused window, as if typed on the keyboard.", ui=True,
      text=Param("string", "Exact text to type"))
def type_text(text: str) -> str:
    keyboard.write(text, delay=0.005)
    return f"Typed {len(text)} characters."


@tool("press_keys", "Press a key or shortcut in the focused window, e.g. enter, ctrl+s, alt+tab, ctrl+shift+t.",
      ui=True, keys=Param("string", "Key or shortcut"))
def press_keys(keys: str) -> str:
    combo = normalize_keys(keys)
    try:
        keyboard.send(combo)
    except ValueError as exc:
        raise SkillError(f"I don't know the key {keys} ({exc}).")
    time.sleep(0.05)
    return f"Pressed {combo}."


@tool("read_clipboard", "Read the text currently on the clipboard.")
def read_clipboard() -> str:
    text = pyperclip.paste() or ""
    if not text.strip():
        return "The clipboard is empty."
    return text if len(text) <= 2000 else text[:2000] + " …(truncated)"


@tool("copy_to_clipboard", "Put text on the clipboard.", text=Param("string", "Text to copy"))
def copy_to_clipboard(text: str) -> str:
    pyperclip.copy(text)
    return "Copied to the clipboard."
