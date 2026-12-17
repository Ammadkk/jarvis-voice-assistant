"""Screen capture helpers."""
from __future__ import annotations

import io

import mss
from PIL import Image

from ..core import ctx


def _mss():
    return (getattr(mss, "MSS", None) or mss.mss)()


def grab(region: tuple[int, int, int, int] | None = None) -> tuple[Image.Image, int, int]:
    """Capture (left, top, right, bottom) or the monitor with the active window. Returns image, origin x, y."""
    if region is None:
        region = active_monitor_rect()
    left, top, right, bottom = region
    with _mss() as sct:
        shot = sct.grab({"left": left, "top": top, "width": right - left, "height": bottom - top})
    return Image.frombytes("RGB", shot.size, shot.rgb), left, top


def active_monitor_rect() -> tuple[int, int, int, int]:
    try:
        from ..skills.winutil import foreground_window, monitor_rect_for

        return tuple(monitor_rect_for(foreground_window()))  # type: ignore[return-value]
    except Exception:
        with _mss() as sct:
            m = sct.monitors[1]
            return m["left"], m["top"], m["left"] + m["width"], m["top"] + m["height"]


def screenshot_for_model(max_width: int = 1280, quality: int = 70) -> tuple[bytes, int, int]:
    """JPEG of the active monitor, downscaled. Remembers the mapping so click_at can map back."""
    img, ox, oy = grab()
    scale = 1.0
    if img.width > max_width:
        scale = max_width / img.width
        img = img.resize((max_width, round(img.height * scale)), Image.LANCZOS)
    ctx.last_shot = (ox, oy, scale)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue(), img.width, img.height
