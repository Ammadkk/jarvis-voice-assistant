"""Tool registry shared by the rule router, the local LLM and Gemini."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .core import AbortedError, SkillError, ctx, ensure_com

log = logging.getLogger(__name__)


@dataclass
class Param:
    type: str  # "string" | "integer" | "number" | "boolean"
    description: str
    required: bool = True
    enum: list[str] | None = None


@dataclass
class Tool:
    name: str
    description: str
    func: Callable[..., Any]
    params: dict[str, Param]
    dangerous: bool = False   # ask before running
    ui: bool = False          # acts on the focused window (restore focus first)
    vision_only: bool = False  # only offered to the vision model (e.g. click_at)


@dataclass
class ToolCall:
    name: str
    args: dict = field(default_factory=dict)


@dataclass
class ToolResult:
    ok: bool
    output: str
    declined: bool = False


REGISTRY: dict[str, Tool] = {}


def tool(tool_name: str, description: str, /, *, dangerous: bool = False, ui: bool = False,
         vision_only: bool = False, **params: Param):
    def deco(fn):
        REGISTRY[tool_name] = Tool(tool_name, description, fn, params, dangerous, ui, vision_only)
        return fn

    return deco


def json_schema(t: Tool) -> dict:
    props = {}
    for key, p in t.params.items():
        prop: dict = {"type": p.type, "description": p.description}
        if p.enum:
            prop["enum"] = p.enum
        props[key] = prop
    return {"type": "object", "properties": props,
            "required": [k for k, p in t.params.items() if p.required]}


def available_tools(include_vision: bool = False) -> list[Tool]:
    return [t for t in REGISTRY.values() if include_vision or not t.vision_only]


def ollama_tools() -> list[dict]:
    return [{"type": "function",
             "function": {"name": t.name, "description": t.description, "parameters": json_schema(t)}}
            for t in available_tools()]


def coerce_args(t: Tool, args: dict | None) -> dict:
    """Small models send '30' for 30, extra keys, etc. Clean that up."""
    args = dict(args or {})
    out = {}
    for key, p in t.params.items():
        if key not in args or args[key] in (None, ""):
            if p.required:
                raise ValueError(f"missing '{key}'")
            continue
        value = args[key]
        try:
            if p.type == "integer":
                value = int(round(float(str(value).strip().rstrip("%"))))
            elif p.type == "number":
                value = float(str(value).strip().rstrip("%"))
            elif p.type == "boolean":
                value = value if isinstance(value, bool) else str(value).strip().lower() in ("true", "1", "yes", "on")
            else:
                value = str(value)
        except (TypeError, ValueError):
            raise ValueError(f"'{key}' should be a {p.type}, got {args[key]!r}")
        if p.enum and value not in p.enum:
            raise ValueError(f"'{key}' must be one of {p.enum}")
        out[key] = value
    return out


def _restore_focus() -> None:
    hwnd = ctx.target_hwnd
    if not hwnd:
        return
    try:
        import win32gui
        import win32process

        fg = win32gui.GetForegroundWindow()
        _, fg_pid = win32process.GetWindowThreadProcessId(fg)
        if fg_pid == ctx.pid and win32gui.IsWindow(hwnd):
            from .skills.winutil import focus_window

            focus_window(hwnd)
            time.sleep(0.15)
    except Exception:
        log.debug("focus restore failed", exc_info=True)


def describe_call(call: ToolCall) -> str:
    t = REGISTRY.get(call.name)
    what = t.description.split(".")[0] if t else call.name
    args = ", ".join(f"{k}={v!r}" for k, v in call.args.items())
    return f"{what}" + (f" ({args})" if args else "")


def execute(call: ToolCall) -> ToolResult:
    t = REGISTRY.get(call.name)
    if t is None:
        return ToolResult(False, f"Unknown tool '{call.name}'. Available: {', '.join(REGISTRY)}")
    ctx.check_abort()
    try:
        args = coerce_args(t, call.args)
    except ValueError as exc:
        return ToolResult(False, f"Bad arguments for {t.name}: {exc}")
    if t.dangerous and ctx.config.get("safety", {}).get("confirm_dangerous", True):
        if not ctx.confirm(f"Allow Jarvis to: {describe_call(ToolCall(t.name, args))}?"):
            return ToolResult(False, "The user declined.", declined=True)
    ensure_com()
    if t.ui:
        _restore_focus()
    started = time.perf_counter()
    try:
        out = t.func(**args)
        result = ToolResult(True, "Done." if out is None else str(out))
    except AbortedError:
        raise
    except SkillError as exc:
        result = ToolResult(False, str(exc))
    except Exception as exc:  # unexpected bug in a skill: report, don't crash
        log.exception("tool %s failed", t.name)
        result = ToolResult(False, f"ERROR in {t.name}: {type(exc).__name__}: {exc}")
    finally:
        ctx.anchor_mouse(ui_action=t.ui)
    log.info("tool %s(%s) -> ok=%s in %.2fs: %s", t.name, args, result.ok,
             time.perf_counter() - started, result.output[:200])
    return result
