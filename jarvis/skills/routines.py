"""User-defined routines from routines.yaml, e.g. 'work mode'."""
from __future__ import annotations

import time

import yaml

from ..config import ROOT
from ..core import SkillError
from ..tools import Param, ToolCall, execute, tool

ROUTINES_FILE = ROOT / "routines.yaml"


def load_routines() -> dict:
    if not ROUTINES_FILE.exists():
        return {}
    with open(ROUTINES_FILE, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return {str(k).lower(): v for k, v in data.items()}


def routine_names() -> list[str]:
    try:
        return list(load_routines())
    except yaml.YAMLError:
        return []


@tool("run_routine", "Run a saved routine (a list of steps) by name, e.g. 'work mode'.",
      name=Param("string", "Routine name"))
def run_routine(name: str) -> str:
    routines = load_routines()
    key = name.lower().strip()
    routine = routines.get(key) or routines.get(f"{key} mode") or routines.get(key.removesuffix(" mode"))
    if routine is None:
        raise SkillError(f"There's no routine called {name}. Known: {', '.join(routines) or 'none'}.")
    failures = []
    for step in routine.get("steps", []):
        (tool_name, args), = step.items()
        result = execute(ToolCall(tool_name, args or {}))
        if not result.ok:
            failures.append(f"{tool_name}: {result.output}")
        time.sleep(float(routine.get("delay", 0.6)))
    said = routine.get("say") or f"{name} is ready."
    if failures:
        said += " Some steps failed: " + "; ".join(failures)
    return said
