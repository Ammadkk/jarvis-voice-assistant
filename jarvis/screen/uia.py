"""Click things by name using Windows UI Automation (the accessibility tree) - no vision model needed.

Also registers the screen tools: click_element, click_text, list_ui_elements, read_screen_text, click_at.
"""
from __future__ import annotations

import difflib
import logging
import time

import uiautomation as auto

from ..core import SkillError, ctx
from ..tools import Param, tool

log = logging.getLogger(__name__)

CLICKABLE = {
    "ButtonControl", "MenuItemControl", "HyperlinkControl", "TabItemControl", "ListItemControl",
    "CheckBoxControl", "RadioButtonControl", "TreeItemControl", "SplitButtonControl", "ComboBoxControl",
    "DataItemControl", "MenuBarControl", "EditControl", "DocumentControl",
}
INTERESTING = CLICKABLE | {"TextControl", "ImageControl"}


def _root_control():
    from ..skills.winutil import foreground_window

    return auto.ControlFromHandle(foreground_window())


def _walk(max_nodes: int = 2500, max_seconds: float = 4.0):
    root = _root_control()
    if root is None:
        raise SkillError("I can't see the active window.")
    deadline = time.monotonic() + max_seconds
    count = 0
    for ctrl, _depth in auto.WalkControl(root, includeTop=False, maxDepth=30):
        count += 1
        if count > max_nodes or time.monotonic() > deadline:
            break
        yield ctrl


def _visible(ctrl) -> bool:
    try:
        r = ctrl.BoundingRectangle
        return not ctrl.IsOffscreen and r.width() > 0 and r.height() > 0
    except Exception:
        return False


def _score(want: str, name: str) -> float:
    n = name.lower().strip()
    if not n:
        return 0.0
    if n == want:
        return 1.0
    # "Save" should match "Save (Ctrl+S)" and "Send" should match "Send message"
    if n.startswith(want + " ") or n.startswith(want + "("):
        return 0.9
    if want in n:
        return 0.75 - min(len(n) - len(want), 40) * 0.005
    return difflib.SequenceMatcher(None, want, n).ratio() * 0.7


def find_element(name: str):
    want = name.lower().strip().removeprefix("the ").strip()
    best, best_score = None, 0.0
    for ctrl in _walk():
        try:
            score = _score(want, ctrl.Name or "")
            if score < 0.55:
                continue
            if ctrl.ControlTypeName in CLICKABLE:
                score += 0.1
            if not _visible(ctrl):
                score -= 0.3
        except Exception:
            continue
        if score > best_score:
            best, best_score = ctrl, score
    return best if best_score >= 0.6 else None


def _click_point(x: int, y: int) -> None:
    auto.Click(x, y, waitTime=0.1)


@tool("click_element", "Click a button, link, menu item or tab in the current window by its visible label.",
      ui=True, name=Param("string", "The label, e.g. Send, File, Save, Downloads"))
def click_element(name: str) -> str:
    with auto.UIAutomationInitializerInThread():
        ctrl = find_element(name)
        if ctrl is not None and _visible(ctrl):
            r = ctrl.BoundingRectangle
            _click_point((r.left + r.right) // 2, (r.top + r.bottom) // 2)
            return f"Clicked {ctrl.Name[:50]}."
        if ctrl is not None:  # off-screen: try the Invoke pattern instead of a mouse click
            try:
                ctrl.GetInvokePattern().Invoke()
                return f"Clicked {ctrl.Name[:50]}."
            except Exception:
                pass
    # Fallback: find the words on screen with OCR
    return click_text(name)


@tool("click_text", "Find text on the screen with OCR and click it (for things click_element can't find).",
      ui=True, text=Param("string", "The visible text to click"))
def click_text(text: str) -> str:
    from .ocr import find_text

    box = find_text(text)
    if box is None:
        raise SkillError(f"I couldn't find '{text}' on the screen.")
    _click_point(box.x + box.w // 2, box.y + box.h // 2)
    return f"Clicked '{box.text}'."


@tool("list_ui_elements", "List the clickable elements (buttons, links, menus, fields) in the current window, "
      "to learn their exact labels.")
def list_ui_elements(limit: int = 80) -> str:
    with auto.UIAutomationInitializerInThread():
        root = _root_control()
        title = root.Name if root else "?"
        seen, lines = set(), []
        for ctrl in _walk():
            try:
                kind = ctrl.ControlTypeName
                name = (ctrl.Name or "").strip()
                if kind not in INTERESTING or not name or not _visible(ctrl):
                    continue
                key = (kind, name)
                if key in seen:
                    continue
                seen.add(key)
                lines.append(f"[{kind.removesuffix('Control')}] {name[:70]}")
            except Exception:
                continue
            if len(lines) >= limit:
                break
    if not lines:
        return f"Window '{title}' exposes no labelled elements; try read_screen_text or click_text."
    return f"Window: {title}\n" + "\n".join(lines)


@tool("read_screen_text", "Read all the text visible on the screen (OCR).")
def read_screen_text() -> str:
    from .ocr import screen_text

    text = screen_text()
    return text[:3000] if text.strip() else "I don't see any text on the screen."


@tool("click_at", "Click at pixel coordinates of the most recent screenshot you were shown.", ui=True,
      vision_only=True, x=Param("integer", "x in screenshot pixels"), y=Param("integer", "y in screenshot pixels"),
      double=Param("boolean", "Double-click", required=False))
def click_at(x: int, y: int, double: bool = False) -> str:
    if ctx.last_shot is None:
        raise SkillError("No screenshot has been taken yet.")
    ox, oy, scale = ctx.last_shot
    sx, sy = ox + round(x / scale), oy + round(y / scale)
    if double:
        auto.Click(sx, sy, waitTime=0.05)
    _click_point(sx, sy)
    return f"Clicked at ({sx}, {sy})."
