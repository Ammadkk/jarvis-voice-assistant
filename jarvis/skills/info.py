"""Time and date."""
from __future__ import annotations

import datetime as dt

from ..tools import tool


@tool("tell_time", "Say the current time.")
def tell_time() -> str:
    return f"It's {dt.datetime.now():%I:%M %p}".replace("It's 0", "It's ") + "."


@tool("tell_date", "Say today's date.")
def tell_date() -> str:
    now = dt.datetime.now()
    return f"Today is {now:%A, %B} {now.day}, {now.year}."
