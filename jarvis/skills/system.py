"""Volume, brightness, power, screenshots, battery, settings pages."""
from __future__ import annotations

import ctypes
import datetime as dt
import os
import subprocess
from pathlib import Path

import psutil
import win32con

from ..core import SkillError
from ..tools import Param, tool
from .winutil import tap_key


# --- volume -----------------------------------------------------------------
def _endpoint():
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    dev = AudioUtilities.GetSpeakers()
    ev = getattr(dev, "EndpointVolume", None)  # newer pycaw
    if ev is not None:
        return ev
    from ctypes import POINTER, cast

    from comtypes import CLSCTX_ALL

    iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def get_volume() -> int:
    return round(_endpoint().GetMasterVolumeLevelScalar() * 100)


@tool("set_volume", "Set the speaker volume to a level from 0 to 100.",
      level=Param("integer", "Volume 0-100"))
def set_volume(level: int) -> str:
    level = max(0, min(100, level))
    ev = _endpoint()
    ev.SetMute(0, None)
    ev.SetMasterVolumeLevelScalar(level / 100, None)
    return f"Volume set to {level} percent."


@tool("change_volume", "Turn the volume up or down by an amount (negative = quieter).",
      delta=Param("integer", "Change in percent, e.g. 10 or -10"))
def change_volume(delta: int) -> str:
    return set_volume(get_volume() + delta)


@tool("mute", "Mute or unmute the speakers.", on=Param("boolean", "true to mute, false to unmute"))
def mute(on: bool) -> str:
    _endpoint().SetMute(1 if on else 0, None)
    return "Muted." if on else "Unmuted."


# --- brightness ---------------------------------------------------------------
@tool("set_brightness", "Set screen brightness from 0 to 100.", level=Param("integer", "Brightness 0-100"))
def set_brightness(level: int) -> str:
    import screen_brightness_control as sbc

    level = max(0, min(100, level))
    try:
        sbc.set_brightness(level)
    except Exception as exc:
        raise SkillError(f"I can't change the brightness on this screen ({exc}).")
    return f"Brightness set to {level} percent."


@tool("change_brightness", "Make the screen brighter or dimmer by an amount (negative = dimmer).",
      delta=Param("integer", "Change in percent, e.g. 20 or -20"))
def change_brightness(delta: int) -> str:
    import screen_brightness_control as sbc

    try:
        current = sbc.get_brightness()[0]
    except Exception as exc:
        raise SkillError(f"I can't read the brightness on this screen ({exc}).")
    return set_brightness(current + delta)


# --- power ------------------------------------------------------------------------
@tool("lock_pc", "Lock the computer.")
def lock_pc() -> str:
    ctypes.windll.user32.LockWorkStation()
    return "Locking the computer."


@tool("sleep_pc", "Put the computer to sleep.", dangerous=True)
def sleep_pc() -> str:
    subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
    return "Going to sleep."


@tool("shutdown_pc", "Shut down the computer (in 30 seconds; say 'cancel shutdown' to stop).", dangerous=True)
def shutdown_pc() -> str:
    subprocess.run(["shutdown", "/s", "/t", "30"], creationflags=subprocess.CREATE_NO_WINDOW)
    return "Shutting down in 30 seconds. Say cancel shutdown to stop it."


@tool("restart_pc", "Restart the computer (in 30 seconds; say 'cancel shutdown' to stop).", dangerous=True)
def restart_pc() -> str:
    subprocess.run(["shutdown", "/r", "/t", "30"], creationflags=subprocess.CREATE_NO_WINDOW)
    return "Restarting in 30 seconds. Say cancel shutdown to stop it."


@tool("cancel_shutdown", "Cancel a pending shutdown or restart.")
def cancel_shutdown() -> str:
    r = subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return "Shutdown cancelled." if r.returncode == 0 else "There was no shutdown to cancel."


# --- screenshot / status --------------------------------------------------------
@tool("take_screenshot", "Save a screenshot of the whole screen to Pictures\\Screenshots.")
def take_screenshot() -> str:
    import mss
    import mss.tools

    folder = Path(os.path.expanduser("~")) / "Pictures" / "Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"jarvis_{dt.datetime.now():%Y%m%d_%H%M%S}.png"
    factory = getattr(mss, "MSS", None) or mss.mss
    with factory() as sct:
        shot = sct.grab(sct.monitors[0])
        mss.tools.to_png(shot.rgb, shot.size, output=str(path))
    return f"Screenshot saved to {path}."


@tool("battery_status", "Tell the battery level and whether it is charging.")
def battery_status() -> str:
    b = psutil.sensors_battery()
    if b is None:
        return "This computer has no battery."
    state = "charging" if b.power_plugged else "on battery"
    extra = ""
    if not b.power_plugged and b.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN):
        extra = f", about {b.secsleft // 3600} hours {b.secsleft % 3600 // 60} minutes left"
    return f"Battery is at {round(b.percent)} percent, {state}{extra}."


@tool("system_status", "Report CPU, memory and disk usage.")
def system_status() -> str:
    cpu = psutil.cpu_percent(interval=0.5)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage(os.path.expanduser("~"))
    return (f"CPU at {cpu:.0f} percent, memory at {mem.percent:.0f} percent "
            f"({mem.available / 2**30:.1f} GB free), disk {disk.percent:.0f} percent full.")


SETTINGS_PAGES = {
    "wifi": "ms-settings:network-wifi", "network": "ms-settings:network", "bluetooth": "ms-settings:bluetooth",
    "display": "ms-settings:display", "sound": "ms-settings:sound", "battery": "ms-settings:batterysaver",
    "power": "ms-settings:powersleep", "apps": "ms-settings:appsfeatures", "updates": "ms-settings:windowsupdate",
    "update": "ms-settings:windowsupdate", "privacy": "ms-settings:privacy", "personalization": "ms-settings:personalization",
    "wallpaper": "ms-settings:personalization-background", "notifications": "ms-settings:notifications",
    "storage": "ms-settings:storagesense", "mouse": "ms-settings:mousetouchpad", "keyboard": "ms-settings:typing",
    "time": "ms-settings:dateandtime", "language": "ms-settings:regionlanguage", "accounts": "ms-settings:yourinfo",
    "home": "ms-settings:",
}


@tool("open_settings", "Open a Windows Settings page, e.g. wifi, bluetooth, display, sound, updates.",
      page=Param("string", "Settings page name"))
def open_settings(page: str) -> str:
    key = page.lower().replace("-", "").replace(" settings", "").strip()
    uri = SETTINGS_PAGES.get(key)
    if uri is None:
        uri = next((v for k, v in SETTINGS_PAGES.items() if k in key), "ms-settings:")
    os.startfile(uri)
    return f"Opening {page} settings."


# --- media -------------------------------------------------------------------------
MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}


@tool("media_control", "Control music/video playback: play_pause, next, previous, stop.",
      action=Param("string", "Playback action", enum=list(MEDIA_KEYS)))
def media_control(action: str) -> str:
    tap_key(MEDIA_KEYS[action])
    return {"play_pause": "Toggled play and pause.", "next": "Next track.",
            "previous": "Previous track.", "stop": "Stopped playback."}[action]
