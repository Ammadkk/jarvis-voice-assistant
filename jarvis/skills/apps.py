"""Open, close, switch and list applications."""
from __future__ import annotations

import difflib
import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

from ..config import DATA_DIR
from ..core import SkillError
from ..tools import Param, tool
from .winutil import close_window, focus_window, list_windows

log = logging.getLogger(__name__)

# Spoken name -> canonical Start-menu name (or an executable / URI)
ALIASES = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "command prompt": "cmd.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "task manager": "taskmgr.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "my files": "explorer.exe",
    "control panel": "control.exe",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "terminal": "windows terminal",
    "chrome": "google chrome",
    "google chrome": "google chrome",
    "edge": "microsoft edge",
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "code": "visual studio code",
    "word": "word",
    "ms word": "word",
    "excel": "excel",
    "powerpoint": "powerpoint",
    "outlook": "outlook",
    "teams": "microsoft teams",
    "store": "microsoft store",
    "camera": "camera",
    "photos": "photos",
}

# Spoken name -> process names, for close/switch
PROCESS_ALIASES = {
    "chrome": ["chrome"], "google chrome": ["chrome"], "edge": ["msedge"], "microsoft edge": ["msedge"],
    "vs code": ["code"], "vscode": ["code"], "visual studio code": ["code"], "code": ["code"],
    "word": ["winword"], "excel": ["excel"], "powerpoint": ["powerpnt"], "outlook": ["outlook", "olk"],
    "file explorer": ["explorer"], "explorer": ["explorer"], "files": ["explorer"],
    "task manager": ["taskmgr"], "command prompt": ["cmd"], "terminal": ["windowsterminal"],
    "teams": ["ms-teams", "teams"], "firefox": ["firefox"], "spotify": ["spotify"], "slack": ["slack"],
    "whatsapp": ["whatsapp", "whatsapp.root"], "discord": ["discord"], "notepad": ["notepad"],
    "calculator": ["calculatorapp", "calculator"], "paint": ["mspaint"],
}

_JUNK = ("uninstall", "readme", "release notes", "documentation", "help", "license", "website")
_START_APPS_FILE = DATA_DIR / "start_apps.json"
_start_apps: list[dict] | None = None


def _load_start_apps(refresh: bool = False) -> list[dict]:
    """Every app in the Start menu (desktop + Store apps), via Get-StartApps."""
    global _start_apps
    if _start_apps is not None and not refresh:
        return _start_apps
    if not refresh and _START_APPS_FILE.exists() and time.time() - _START_APPS_FILE.stat().st_mtime < 86400:
        try:
            _start_apps = json.loads(_START_APPS_FILE.read_text(encoding="utf-8"))
            return _start_apps
        except ValueError:
            pass
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
        apps = json.loads(out) if out.strip() else []
        if isinstance(apps, dict):
            apps = [apps]
    except (subprocess.SubprocessError, ValueError, OSError):
        log.exception("Get-StartApps failed")
        apps = []
    _start_apps = apps
    try:
        _START_APPS_FILE.write_text(json.dumps(apps), encoding="utf-8")
    except OSError:
        pass
    return apps


def _score(query: str, name: str) -> float:
    q, n = query.lower(), name.lower()
    if q == n:
        return 1.0
    if n.startswith(q + " ") or n.startswith(q):
        return 0.92 - min(len(n) - len(q), 30) * 0.003
    words = q.split()
    if all(w in n.split() for w in words):
        return 0.88 - min(len(n) - len(q), 30) * 0.003
    if all(w in n for w in words):
        return 0.8
    return difflib.SequenceMatcher(None, q, n).ratio() * 0.85


def find_start_app(query: str) -> dict | None:
    best, best_score = None, 0.0
    for refresh in (False, True):
        for app in _load_start_apps(refresh):
            name = app.get("Name") or ""
            if any(j in name.lower() for j in _JUNK) and not any(j in query for j in _JUNK):
                continue
            s = _score(query, name)
            if s > best_score:
                best, best_score = app, s
        if best_score >= 0.72:
            return best
    return None


def _wait_for_new_window(before: set[int], timeout: float = 6.0) -> str | None:
    """After launching, wait for the app's window and focus it, so a following 'type ...' lands there."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.25)
        new = [w for w in list_windows() if w.hwnd not in before]
        if new:
            time.sleep(0.4)  # let it finish drawing
            focus_window(new[0].hwnd)
            return new[0].title
    return None


def _launch(target: str) -> None:
    if target.endswith(":") or "://" in target:
        os.startfile(target)
    else:
        subprocess.Popen([target], creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)


@tool("open_app", "Open (launch) an application by name, e.g. notepad, chrome, spotify, excel.",
      name=Param("string", "App name as the user said it"))
def open_app(name: str) -> str:
    query = name.lower().strip().removeprefix("the ").removesuffix(" app").strip()
    target = ALIASES.get(query, query)
    before = {w.hwnd for w in list_windows()}
    launched = None
    if target.endswith(".exe") or target.endswith(":"):
        exe = shutil.which(target) if target.endswith(".exe") else target
        if exe:
            _launch(exe)
            launched = name
    if launched is None:
        app = find_start_app(target) or (find_start_app(query) if target != query else None)
        if app:
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app['AppID']}"])
            launched = app["Name"]
    if launched is None:
        exe = shutil.which(query) or shutil.which(query.replace(" ", ""))
        if exe:
            _launch(exe)
            launched = name
    if launched is None:
        raise SkillError(f"I couldn't find an app called {name}.")
    already_open = match_windows(query)
    if _wait_for_new_window(before, timeout=2.0 if already_open else 6.0) is None and already_open:
        focus_window(already_open[0].hwnd)  # single-instance apps just come to the front
    return f"Opening {launched}."


def match_windows(name: str):
    query = name.lower().strip().removeprefix("the ").removesuffix(" app").removesuffix(" window").strip()
    procs = PROCESS_ALIASES.get(query, [query.replace(" ", "")])
    wins = list_windows()
    hits = [w for w in wins if w.exe in procs]
    if not hits:
        hits = [w for w in wins if query in w.title.lower() or query.replace(" ", "") == w.exe]
    return hits


@tool("close_app", "Close all windows of an application (politely, so it can ask to save).",
      name=Param("string", "App name, e.g. chrome, notepad"))
def close_app(name: str) -> str:
    hits = match_windows(name)
    if not hits:
        return f"{name} doesn't seem to be open."
    for w in hits:
        close_window(w.hwnd)
    return f"Closed {len(hits)} {name} window{'s' if len(hits) != 1 else ''}."


@tool("switch_to_app", "Bring an open application's window to the front.",
      name=Param("string", "App name or part of the window title"))
def switch_to_app(name: str) -> str:
    hits = match_windows(name)
    if not hits:
        raise SkillError(f"{name} isn't open.")
    focus_window(hits[0].hwnd)
    return f"Switched to {hits[0].title[:60]}."


@tool("list_open_windows", "List the titles of all open windows.")
def list_open_windows() -> str:
    wins = list_windows()
    if not wins:
        return "No windows are open."
    return "Open windows:\n" + "\n".join(f"- {w.title[:80]} ({w.exe})" for w in wins[:30])
