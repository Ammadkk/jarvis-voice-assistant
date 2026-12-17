"""Windows' built-in OCR engine (free, offline) via pywinrt."""
from __future__ import annotations

import asyncio
import io
import re
from dataclasses import dataclass

from PIL import Image

from ..core import SkillError
from .capture import grab


@dataclass
class OcrWord:
    text: str
    x: int  # screen coordinates
    y: int
    w: int
    h: int


@dataclass
class OcrLine:
    text: str
    words: list[OcrWord]


async def _recognize(img: Image.Image):
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    buf = io.BytesIO()
    img.save(buf, "PNG")
    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(buf.getvalue())
    await writer.store_async()
    writer.detach_stream()
    stream.seek(0)
    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise SkillError("Windows OCR isn't available for your language. Add an OCR language pack in Settings.")
    return await engine.recognize_async(bitmap)


def ocr_region(region: tuple[int, int, int, int] | None = None) -> list[OcrLine]:
    img, ox, oy = grab(region)
    # OCR reads small UI text better when enlarged a little
    scale = 1.5 if img.width < 2200 else 1.0
    if scale != 1.0:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    result = asyncio.run(_recognize(img))
    lines = []
    for line in result.lines:
        words = []
        for w in line.words:
            r = w.bounding_rect
            words.append(OcrWord(w.text, ox + round(r.x / scale), oy + round(r.y / scale),
                                 round(r.width / scale), round(r.height / scale)))
        lines.append(OcrLine(line.text, words))
    return lines


def screen_text(region=None) -> str:
    return "\n".join(line.text for line in ocr_region(region))


def _norm(s: str) -> str:
    return re.sub(r"[^\w]+", " ", s.lower()).strip()


def find_text(target: str, region=None) -> OcrWord | None:
    """Find the words on screen; returns a box covering the whole phrase."""
    want = _norm(target).split()
    if not want:
        return None
    best = None
    for line in ocr_region(region):
        norms = [_norm(w.text) for w in line.words]
        for i in range(len(norms) - len(want) + 1):
            window = norms[i:i + len(want)]
            exact = window == want
            loose = all(a.startswith(b) or b in a for a, b in zip(window, want))
            if exact or loose:
                ws = line.words[i:i + len(want)]
                box = OcrWord(" ".join(w.text for w in ws), ws[0].x, min(w.y for w in ws),
                              ws[-1].x + ws[-1].w - ws[0].x, max(w.h for w in ws))
                if exact:
                    return box
                best = best or box
    return best
