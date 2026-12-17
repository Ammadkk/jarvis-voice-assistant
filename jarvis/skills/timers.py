"""Timers and reminders (they live while Jarvis is running)."""
from __future__ import annotations

import datetime as dt
import re
import threading
import time
import winsound
from dataclasses import dataclass

from ..core import SkillError, ctx
from ..tools import Param, tool


@dataclass
class _Timer:
    label: str
    due: float
    handle: threading.Timer


_timers: list[_Timer] = []
_lock = threading.Lock()


def _human(seconds: float) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h} hour{'s' if h != 1 else ''}")
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if s and not h:
        parts.append(f"{s} second{'s' if s != 1 else ''}")
    return " and ".join(parts) or "0 seconds"


def _fire(t: _Timer) -> None:
    with _lock:
        if t in _timers:
            _timers.remove(t)
    for _ in range(3):
        winsound.Beep(880, 250)
        time.sleep(0.1)
    ctx.notify(t.label)


def _schedule(seconds: float, message: str) -> _Timer:
    t = _Timer(message, time.time() + seconds, None)  # type: ignore[arg-type]
    t.handle = threading.Timer(seconds, _fire, args=(t,))
    t.handle.daemon = True
    with _lock:
        _timers.append(t)
    t.handle.start()
    return t


@tool("set_timer", "Start a countdown timer.", minutes=Param("number", "Length in minutes (0.5 = 30 seconds)"),
      label=Param("string", "Optional name for the timer", required=False))
def set_timer(minutes: float, label: str = "") -> str:
    if minutes <= 0:
        raise SkillError("The timer needs a length.")
    secs = minutes * 60
    name = f"{label} timer" if label else "timer"
    _schedule(secs, f"Your {_human(secs)} {name} is done.")
    return f"Timer set for {_human(secs)}."


@tool("set_reminder", "Remind the user about something after some minutes.",
      text=Param("string", "What to remind about"), minutes=Param("number", "Minutes from now"))
def set_reminder(text: str, minutes: float) -> str:
    if minutes <= 0:
        raise SkillError("When should I remind you?")
    _schedule(minutes * 60, f"Reminder: {text}")
    return f"I'll remind you to {text} in {_human(minutes * 60)}."


def _parse_clock(time_text: str) -> dt.datetime:
    t = time_text.lower().replace(".", "").strip()
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", t)
    if not m:
        raise SkillError(f"I didn't understand the time {time_text}.")
    hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        raise SkillError(f"{time_text} isn't a valid time.")
    now = dt.datetime.now()
    when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if when <= now:
        if ampm is None and hour < 12 and when + dt.timedelta(hours=12) > now:
            when += dt.timedelta(hours=12)  # "at 5" said in the afternoon means 5 pm
        else:
            when += dt.timedelta(days=1)
    return when


@tool("remind_at", "Remind the user about something at a clock time, e.g. 5pm or 17:30.",
      text=Param("string", "What to remind about"), time=Param("string", "Clock time like 5pm or 17:30"))
def remind_at(text: str, time: str) -> str:  # noqa: A002 - matches the tool parameter name
    when = _parse_clock(time)
    _schedule((when - dt.datetime.now()).total_seconds(), f"Reminder: {text}")
    clock = f"{when:%I:%M %p}".lstrip("0")
    return f"I'll remind you to {text} at {clock}."


@tool("list_timers", "List running timers and reminders.")
def list_timers() -> str:
    with _lock:
        items = list(_timers)
    if not items:
        return "No timers are running."
    now = time.time()
    return "\n".join(f"- {t.label} (in {_human(t.due - now)})" for t in items)


@tool("cancel_timers", "Cancel all timers and reminders.")
def cancel_timers() -> str:
    with _lock:
        n = len(_timers)
        for t in _timers:
            t.handle.cancel()
        _timers.clear()
    return f"Cancelled {n} timer{'s' if n != 1 else ''}." if n else "No timers were running."
