"""Rule-based intent router: instant, no AI. Anything it can't match goes to the LLM brain.

Pure functions only (no Windows calls) so it is easy to unit-test.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .sites import looks_like_site
from .tools import ToolCall


@dataclass
class Route:
    kind: str  # "tools" | "vision" | "brain"
    calls: list[ToolCall] = field(default_factory=list)


_FILLER = re.compile(
    r"^\s*(?:(?:hey|ok|okay|yo)\s+)?(?:jarvis\b[\s,!.:]*)?(?:(?:please|can you|could you|would you|will you|"
    r"i want you to|i need you to)\s+)*(?:please\s+)?", re.I)

_NUM_WORDS = {
    "zero": 0, "one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "half": 0.5,
    "max": 100, "maximum": 100, "full": 100,
}
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
             "eighth": 8, "ninth": 9, "tenth": 10, "last": -1}

_KEYS = {"enter", "return", "escape", "esc", "tab", "space", "spacebar", "backspace", "delete", "del", "home",
         "end", "page up", "page down", "up", "down", "left", "right", "insert", "caps lock", "print screen",
         "windows", "windows key"} | {f"f{i}" for i in range(1, 13)}
_MODIFIERS = {"ctrl", "control", "alt", "shift", "windows", "win"}


_SHORTCUTS = [
    (r"select all( (the )?text)?", "ctrl+a"),
    (r"copy( (that|this|it|the selection))?", "ctrl+c"),
    (r"cut( (that|this|it))?", "ctrl+x"),
    (r"paste( (that|this|it))?", "ctrl+v"),
    (r"undo( (that|this|it))?", "ctrl+z"),
    (r"redo( (that|this|it))?", "ctrl+y"),
    (r"save( (this|it|that|the file|the document|my work))?", "ctrl+s"),
    (r"(open (a )?)?new tab", "ctrl+t"),
    (r"(refresh|reload)( (the|this) page)?", "f5"),
    (r"scroll down", "page down"),
    (r"scroll up", "page up"),
    (r"(go )?back( a page)?", "alt+left"),
    (r"(go )?forward( a page)?", "alt+right"),
    (r"(zoom in)", "ctrl+plus"),
    (r"(zoom out)", "ctrl+minus"),
    (r"(find|search) (on|in) (this )?page", "ctrl+f"),
    (r"(print( this)?)", "ctrl+p"),
    (r"switch (windows|apps)|alt tab", "alt+tab"),
]


def parse_number(text: str) -> float | None:
    t = text.lower().strip().rstrip("%").replace("percent", "").replace("-", " ").strip()
    if not t:
        return None
    try:
        return float(t)
    except ValueError:
        pass
    total = 0.0
    words = [w for w in t.split() if w != "and"]
    if not words:
        return None
    for w in words:
        if w not in _NUM_WORDS:
            return None
        v = _NUM_WORDS[w]
        if v == 100 and total:
            total *= 100
        else:
            total += v
    return total


def strip_filler(text: str) -> str:
    """Remove 'hey jarvis, could you please' and trailing punctuation/'please'; keep case."""
    t = _FILLER.sub("", text.strip()).strip()
    t = re.sub(r"(?:[\s,]*\b(?:please|for me)\b[.!?]*)+$", "", t, flags=re.I)
    return re.sub(r"[.!?]+$", "", t).strip()


def normalize(text: str) -> str:
    t = strip_filler(text).lower()
    t = t.replace("’", "'")
    # speech-to-text puts sentence breaks where you paused: "open? notepad" -> "open notepad"
    # (only before a space, so "youtube.com" and "2.5" are kept)
    t = re.sub(r"[?!]+(?=\s)|\.+(?=\s)", " ", t)
    t = re.sub(r"[,;]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _tool(tool_name: str, /, **args) -> Route:
    return Route("tools", [ToolCall(tool_name, args)])


def _unit_to_minutes(n: float, unit: str) -> float:
    unit = unit.lower()
    if unit.startswith("sec"):
        return n / 60
    if unit.startswith("hour") or unit.startswith("hr"):
        return n * 60
    return n


_NUM = r"(?P<n>[\w.\-]+(?: [\w\-]+)?(?: and a half)?)"
_UNIT = r"(?P<u>seconds?|secs?|minutes?|mins?|hours?|hrs?)"


def _num(m: re.Match) -> float | None:
    raw = m.group("n")
    half = raw.endswith(" and a half")
    n = parse_number(raw.removesuffix(" and a half"))
    if n is None:
        return None
    return n + 0.5 if half else n


_COMPLEX = re.compile(r"\b(and|then|except|but|if|when|unless|after|before|which|that are|last|latest|"
                      r"recent|previous|every|each)\b")


def _simple_name(name: str) -> bool:
    """App / button names are short. Long or conditional phrases need the AI, not a catch-all rule."""
    return len(name.split()) <= 4 and not _COMPLEX.search(name)


def route_single(original: str, routine_names: list[str] | None = None) -> Route:
    t = normalize(original)
    raw = _FILLER.sub("", original.strip()).strip()  # case- and punctuation-preserving, for typing
    if not t:
        return Route("brain")
    routine_names = [r.lower() for r in (routine_names or [])]

    # --- vision ---------------------------------------------------------------
    if re.search(r"\b(what'?s|what is|describe|explain|summari[sz]e|read|look at|check)\b.*\b(on )?(my |the |this )?screen\b", t) \
            or re.search(r"what (am i|are we) looking at|what do you see|what'?s this (window|page|error)", t):
        return Route("vision")

    # --- info -----------------------------------------------------------------
    if re.fullmatch(r"(what'?s the time|what time is it( now)?|tell me the time|time|current time|the time)", t):
        return _tool("tell_time")
    if re.fullmatch(r"(what'?s the date|what'?s today'?s date|what is the date|what day is (it|today)|"
                    r"today'?s date|date|what'?s today)", t):
        return _tool("tell_date")
    if re.search(r"\bbattery\b", t) and len(t.split()) <= 6:
        return _tool("battery_status")
    if re.fullmatch(r"(system status|how'?s my (pc|computer|system|laptop)( doing)?|(cpu|memory|ram) usage|"
                    r"(pc|computer|system) status)", t):
        return _tool("system_status")
    if re.fullmatch(r"(list|show|what are)( all)?( the| my)? (open )?(windows|apps)( are open)?( open)?|what'?s open", t):
        return _tool("list_open_windows")
    if re.fullmatch(r"(what'?s the )?weather( today| now| like)?", t):
        return _tool("web_search", query="weather")

    # --- volume / brightness -------------------------------------------------
    m = re.fullmatch(r"(?:set |change |turn |put )?(?:the )?(?:volume|sound)(?: level)? (?:to |at )?"
                     r"(?P<n>[\w\- ]+?)(?: percent| %|%)?", t)
    if m and parse_number(m.group("n")) is not None:
        return _tool("set_volume", level=int(parse_number(m.group("n"))))
    if re.fullmatch(r"(turn (it|the volume|the sound) up|volume up|louder|(increase|raise) (the )?volume|"
                    r"make it louder|turn up the (volume|sound))( a (bit|little))?", t):
        return _tool("change_volume", delta=10)
    if re.fullmatch(r"(turn (it|the volume|the sound) down|volume down|quieter|(decrease|lower|reduce) (the )?volume|"
                    r"make it quieter|turn down the (volume|sound))( a (bit|little))?", t):
        return _tool("change_volume", delta=-10)
    m = re.fullmatch(r"(mute|unmute)( the)?( volume| sound| audio| speakers?| computer)?", t)
    if m:
        return _tool("mute", on=m.group(1) == "mute")
    m = re.fullmatch(r"(?:set |change |turn |put )?(?:the )?(?:screen )?brightness (?:to |at )?"
                     r"(?P<n>[\w\- ]+?)(?: percent| %|%)?", t)
    if m and parse_number(m.group("n")) is not None:
        return _tool("set_brightness", level=int(parse_number(m.group("n"))))
    if re.fullmatch(r"(brightness up|brighter|(increase|raise) (the )?brightness|make (it|the screen) brighter)", t):
        return _tool("change_brightness", delta=20)
    if re.fullmatch(r"(brightness down|dimmer|dim (the )?screen|(decrease|lower|reduce) (the )?brightness|"
                    r"make (it|the screen) dimmer)", t):
        return _tool("change_brightness", delta=-20)

    # --- media ------------------------------------------------------------------
    if re.fullmatch(r"(play|pause|resume|unpause)( the)?( music| song| video| media| playback)?", t):
        return _tool("media_control", action="play_pause")
    if re.fullmatch(r"(next|skip)( (the |this ))?( song| track| video)?", t):
        return _tool("media_control", action="next")
    if re.fullmatch(r"(previous|last|go back( to the)?( previous)?)( song| track| video)", t) or t == "previous":
        return _tool("media_control", action="previous")
    if re.fullmatch(r"stop (the )?(music|song|media|playback|video)", t):
        return _tool("media_control", action="stop")

    # --- web --------------------------------------------------------------------
    m = re.fullmatch(r"(?:play|search(?: for)?|find|look up|put on) (?P<q>.+?) on youtube", t) \
        or re.fullmatch(r"(?:search )?youtube (?:for )?(?P<q>.+)", t)
    if m:
        return _tool("youtube_search", query=m.group("q"))
    m = re.fullmatch(r"(?:search|google|look up|search the web)(?: for)? (?P<q>.+?)(?: on google| online| on the web)?", t)
    if m:
        return _tool("web_search", query=m.group("q"))

    # --- power --------------------------------------------------------------------
    pc = r"(?: (?:the|my))?(?: pc| computer| laptop| system| screen)?"
    if re.fullmatch(r"lock" + pc, t):
        return _tool("lock_pc")
    if re.fullmatch(r"(shut ?down|turn off|power off)" + pc, t):
        return _tool("shutdown_pc")
    if re.fullmatch(r"(restart|reboot)" + pc, t):
        return _tool("restart_pc")
    if re.fullmatch(r"(go to sleep|sleep|put" + pc + r" to sleep)" + pc, t):
        return _tool("sleep_pc")
    if re.fullmatch(r"(cancel|abort|stop)( the)? (shut ?down|restart|reboot)", t):
        return _tool("cancel_shutdown")
    if re.fullmatch(r"(take|grab|capture)?( a| the)? ?(screenshot|screen shot|screen capture)", t):
        return _tool("take_screenshot")

    # --- windows --------------------------------------------------------------------
    m = re.fullmatch(r"(minimi[sz]e|maximi[sz]e|restore)( (this|the|current|that))?( window| app)?", t)
    if m:
        verb = m.group(1)
        action = "minimize" if verb.startswith("minimi") else "maximize" if verb.startswith("maximi") else "restore"
        return _tool("window_action", action=action)
    m = re.fullmatch(r"snap( (this|the|that))?( window)?( to)?( the)? (left|right)( side)?", t) \
        or re.fullmatch(r"(?:move|put)( (this|the|that))?( window)? to the (left|right)( side| half)?", t)
    if m:
        side = "left" if " left" in f" {t}" else "right"
        return _tool("window_action", action=f"snap_{side}")
    if re.fullmatch(r"(move|send|put)( (this|the|that))?( window)? to( the)? (next|other|second) (monitor|screen|display)", t):
        return _tool("window_action", action="next_monitor")
    if re.fullmatch(r"close (this|the|current|that) (window|tab)", t) and "tab" not in t:
        return _tool("window_action", action="close")
    if re.fullmatch(r"close (this|the|current|that) tab", t):
        return _tool("press_keys", keys="ctrl+w")
    if re.fullmatch(r"(show|go to)( the)? desktop|minimi[sz]e everything|hide (all|everything)", t):
        return _tool("window_action", action="show_desktop")

    # --- timers -----------------------------------------------------------------------
    m = re.fullmatch(r"(?:set |start )?(?:a |an )?timer (?:for )?" + _NUM + " " + _UNIT, t) \
        or re.fullmatch(r"(?:set |start )?(?:a |an )?" + _NUM + "[ -]" + _UNIT.replace("s?", "") + "s? timer", t)
    if m and _num(m) is not None:
        return _tool("set_timer", minutes=round(_unit_to_minutes(_num(m), m.group("u")), 3))
    m = re.fullmatch(r"remind me (?:to |about )?(?P<what>.+?) in " + _NUM + " " + _UNIT, t)
    if not m:
        m = re.fullmatch(r"remind me in " + _NUM + " " + _UNIT + r" (?:to |about )?(?P<what>.+)", t)
    if m and _num(m) is not None:
        return _tool("set_reminder", text=m.group("what"), minutes=round(_unit_to_minutes(_num(m), m.group("u")), 3))
    m = re.fullmatch(r"remind me (?:to |about )?(?P<what>.+?) at (?P<when>\d{1,2}(?::\d{2})?(?: ?[ap]\.?m\.?)?)", t)
    if m:
        return _tool("remind_at", text=m.group("what"), time=m.group("when").replace(" ", ""))
    if re.fullmatch(r"(cancel|stop|clear|delete)( all)?( the| my)? (timers?|reminders?|alarms?)", t):
        return _tool("cancel_timers")
    if re.fullmatch(r"(list|show|what are)( all)?( the| my)? (timers?|reminders?)|how much time is left", t):
        return _tool("list_timers")

    # --- clipboard / typing / keys ----------------------------------------------------
    if re.fullmatch(r"(read|what'?s (in|on))( my| the)? clipboard", t):
        return _tool("read_clipboard")
    m = re.match(r"^(?:type|dictate)(?: out)?[:\s]+(?P<text>.+)$", raw, re.I | re.S)
    if m:
        return _tool("type_text", text=m.group("text").strip())

    # --- editing shortcuts ------------------------------------------------------------
    for pattern, keys in _SHORTCUTS:
        if re.fullmatch(pattern, t):
            return _tool("press_keys", keys=keys)

    # --- clicking -----------------------------------------------------------------------
    m = re.fullmatch(r"(?:press|hit|push)(?: the)? (?P<k>.+?)(?: key| keys| button)?", t)
    if m:
        k = m.group("k")
        parts = re.split(r"\s*(?:\+| plus | and |\s)\s*", k)
        is_combo = len(parts) > 1 and all(p in _MODIFIERS for p in parts[:-1])
        if k in _KEYS or is_combo or (len(k) == 1 and k.isalnum()):
            return _tool("press_keys", keys=k)
        if _simple_name(k):
            return _tool("click_element", name=k)
    m = re.fullmatch(r"(?:click|tap|select|choose)(?: on)?(?: the)? (?P<name>.+?)(?: button| link| tab| menu| icon| option)?", t)
    if m and _simple_name(m.group("name")):
        return _tool("click_element", name=m.group("name"))

    # --- files & folders -----------------------------------------------------------------
    m = re.fullmatch(r"open (?:my |the )?(?P<f>downloads|documents|desktop|pictures|photos|music|videos)(?: folder)?", t)
    if m:
        return _tool("open_folder", folder=m.group("f"))
    m = re.fullmatch(r"(?:find|search for|locate|where is|where'?s)(?: my| the)? (?:files?|documents?|folders?|pdfs?) "
                     r"(?:called |named |about |with )?(?P<q>.+)", t) \
        or re.fullmatch(r"(?:find|locate|where is|where'?s)(?: my| the)? (?P<q>.+?) (?:files?|documents?|pdfs?|folder)", t)
    if m:
        return _tool("find_files", query=m.group("q"))
    m = re.fullmatch(r"open (?:the )?(?:(?:result|file|number) )?(?P<n>\d+|" + "|".join(_ORDINALS) + r")(?: one| result| file)?", t) \
        or re.fullmatch(r"open (?:result|number|file) (?P<n>\w+)", t)
    if m:
        n = m.group("n")
        num = _ORDINALS.get(n) or parse_number(n)
        if num:
            return _tool("open_search_result", number=int(num))
    if re.fullmatch(r"(tidy|clean|organi[sz]e|sort)( up)?( my| the)? downloads( folder)?", t):
        return _tool("tidy_downloads")
    if re.fullmatch(r"undo( the)? (tidy|clean ?up|organi[sz]ing|sort)( downloads)?", t):
        return _tool("undo_tidy_downloads")

    # --- routines -------------------------------------------------------------------------
    stripped = re.sub(r"^(start|run|activate|begin|enable|turn on|switch to|go into|enter)\s+", "", t)
    stripped = re.sub(r"\s+(on|now)$", "", stripped)
    for rn in routine_names:
        base = rn.removesuffix(" mode").removesuffix(" routine")
        if stripped in (rn, base, f"{base} mode", f"{base} routine", f"my {rn}", f"my {base} routine"):
            return _tool("run_routine", name=rn)

    # --- settings / apps / sites -----------------------------------------------------------
    m = re.fullmatch(r"open (?:the )?(?:windows )?(?P<p>[\w\- ]+?) settings", t)
    if m:
        return _tool("open_settings", page=m.group("p"))
    if t in ("open settings", "settings", "open windows settings"):
        return _tool("open_app", name="settings")

    m = re.fullmatch(r"(?:switch to|go to|bring up|focus(?: on)?|show me|jump to) (?:the )?(?P<name>.+?)(?: window| app)?", t)
    if m and _simple_name(m.group("name")):
        name = m.group("name")
        if looks_like_site(name):
            return _tool("open_website", site=name)
        return _tool("switch_to_app", name=name)
    m = re.fullmatch(r"(?:close|quit|exit|kill) (?:all )?(?:the |my )?(?P<name>.+?)(?: window| windows| app| apps| tabs)?", t)
    if m and _simple_name(m.group("name")):
        return _tool("close_app", name=m.group("name"))
    m = re.fullmatch(r"(?:open|launch|start|run|fire up|load) (?:up )?(?:the |my )?(?P<name>.+?)", t)
    if m and _simple_name(m.group("name")) and not re.search(r"\b(file|document|email|folder)s?$", m.group("name")):
        name = m.group("name")
        if re.search(r"\b(menu|tab)$", name):
            return _tool("click_element", name=re.sub(r"\s+(menu|tab)$", "", name))
        if looks_like_site(name) or name.endswith(" website"):
            return _tool("open_website", site=name.removesuffix(" website"))
        return _tool("open_app", name=name.removesuffix(" app"))

    return Route("brain")


_SPLIT = re.compile(r"\s*(?:,\s*and then|,?\s+and then|,?\s+then|,?\s+and|,|;)\s+", re.I)


def _split_pieces(text: str) -> list[str]:
    """Split on 'and'/'then'/commas, but everything after 'type ...' is text to type."""
    out, pos = [], 0
    for m in _SPLIT.finditer(text):
        piece = text[pos:m.start()]
        if re.match(r"^\s*(?:type|dictate)\b", piece, re.I):
            break
        out.append(piece)
        pos = m.end()
    out.append(text[pos:])
    return out


def route(text: str, routine_names: list[str] | None = None) -> Route:
    """Route a whole utterance. 'open notepad and type hello' becomes two tool calls
    when every piece matches a rule on its own; otherwise the whole sentence is routed."""
    text = _FILLER.sub("", text.strip()).strip()
    pieces = [p for p in _split_pieces(text) if p.strip()]
    if len(pieces) > 1:
        routes = [route_single(p, routine_names) for p in pieces]
        if all(r.kind == "tools" for r in routes):
            return Route("tools", [c for r in routes for c in r.calls])
    return route_single(text, routine_names)
