"""Importing this package registers every tool in jarvis.tools.REGISTRY."""
from . import apps, files, info, keyboard_input, routines, system, timers, web, windows  # noqa: F401
from ..screen import uia  # noqa: F401  (click_element, click_text, list_ui_elements, read_screen_text, click_at)
