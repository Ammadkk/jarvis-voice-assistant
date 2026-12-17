"""Find files, open folders, tidy the Downloads folder (with undo)."""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from ..config import DATA_DIR
from ..core import SkillError, ctx
from ..tools import Param, tool

HOME = Path(os.path.expanduser("~"))
FOLDERS = {
    "downloads": HOME / "Downloads", "documents": HOME / "Documents", "desktop": HOME / "Desktop",
    "pictures": HOME / "Pictures", "photos": HOME / "Pictures", "music": HOME / "Music",
    "videos": HOME / "Videos", "home": HOME,
}
_SKIP_DIRS = {"node_modules", ".git", "__pycache__", "appdata", ".venv", "venv", "$recycle.bin", ".cache"}
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "last": -1}


def _search_roots() -> list[Path]:
    roots = [FOLDERS[k] for k in ("desktop", "documents", "downloads", "pictures", "music", "videos")]
    roots += [p for p in HOME.glob("OneDrive*") if p.is_dir()]
    return [r for r in roots if r.exists()]


@tool("find_files", "Search your Desktop, Documents, Downloads, Pictures, Music, Videos and OneDrive for files "
      "whose name contains the words. Results are numbered so you can open one.",
      query=Param("string", "Words in the file name"))
def find_files(query: str, limit: int = 10, max_seconds: float = 4.0) -> str:
    words = [w for w in query.lower().replace("_", " ").split() if w not in ("file", "files", "the", "my", "called")]
    if not words:
        raise SkillError("What should I search for?")
    hits: list[tuple[float, Path]] = []
    deadline = time.monotonic() + max_seconds
    seen: set[Path] = set()
    for root in _search_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            if time.monotonic() > deadline:
                break
            dirnames[:] = [d for d in dirnames if d.lower() not in _SKIP_DIRS and not d.startswith(".")]
            for name in filenames + dirnames:
                low = name.lower().replace("_", " ").replace("-", " ")
                if all(w in low for w in words):
                    p = Path(dirpath) / name
                    if p not in seen:
                        seen.add(p)
                        try:
                            hits.append((p.stat().st_mtime, p))
                        except OSError:
                            pass
    hits.sort(reverse=True)  # newest first
    ctx.last_search = [str(p) for _, p in hits[:limit]]
    if not hits:
        return f"I didn't find any files matching {query}."
    lines = [f"{i}. {p.name}  ({p.parent})" for i, p in enumerate(map(Path, ctx.last_search), 1)]
    return f"Found {len(hits)} match{'es' if len(hits) != 1 else ''}:\n" + "\n".join(lines)


@tool("open_search_result", "Open one of the files from the last find_files result by its number.",
      number=Param("integer", "Result number, 1 = first, -1 = last"))
def open_search_result(number: int) -> str:
    if not ctx.last_search:
        raise SkillError("There are no search results yet. Ask me to find a file first.")
    idx = number - 1 if number > 0 else number
    try:
        path = ctx.last_search[idx]
    except IndexError:
        raise SkillError(f"There are only {len(ctx.last_search)} results.")
    os.startfile(path)
    return f"Opening {Path(path).name}."


@tool("open_folder", "Open a folder: downloads, documents, desktop, pictures, music, videos, or a full path.",
      folder=Param("string", "Folder name or path"))
def open_folder(folder: str) -> str:
    key = folder.lower().strip().removeprefix("my ").removesuffix(" folder").strip()
    path = FOLDERS.get(key) or Path(folder).expanduser()
    if not path.exists():
        raise SkillError(f"I couldn't find the folder {folder}.")
    os.startfile(path)
    return f"Opening {path.name or path}."


CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic", ".ico", ".tiff"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".xls", ".xlsx", ".csv", ".ppt", ".pptx", ".md", ".epub"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"},
    "Installers": {".exe", ".msi", ".msix", ".appx", ".bat", ".cmd"},
    "Videos": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".flv"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus"},
    "Code": {".py", ".js", ".ts", ".json", ".html", ".css", ".java", ".c", ".cpp", ".cs", ".go", ".rs", ".sql", ".ipynb", ".yaml", ".yml"},
}
_PARTIAL = {".crdownload", ".part", ".tmp", ".download", ".partial"}
_TIDY_LOG = DATA_DIR / "last_tidy.json"


@tool("tidy_downloads", "Sort loose files in the Downloads folder into sub-folders by type "
      "(Images, Documents, Archives, Installers, Videos, Audio, Code, Other). Can be undone.", dangerous=True)
def tidy_downloads() -> str:
    root = FOLDERS["downloads"]
    moves = []
    now = time.time()
    for p in root.iterdir():
        if not p.is_file() or p.suffix.lower() in _PARTIAL or p.name.startswith("."):
            continue
        if now - p.stat().st_mtime < 120:  # might still be downloading
            continue
        cat = next((c for c, exts in CATEGORIES.items() if p.suffix.lower() in exts), "Other")
        dest_dir = root / cat
        dest_dir.mkdir(exist_ok=True)
        dest = dest_dir / p.name
        n = 1
        while dest.exists():
            dest = dest_dir / f"{p.stem} ({n}){p.suffix}"
            n += 1
        shutil.move(str(p), str(dest))
        moves.append([str(p), str(dest)])
    _TIDY_LOG.write_text(json.dumps(moves, indent=1), encoding="utf-8")
    if not moves:
        return "Downloads is already tidy."
    return f"Moved {len(moves)} files into folders. Say undo tidy to put them back."


@tool("undo_tidy_downloads", "Put back the files moved by the last tidy_downloads.")
def undo_tidy_downloads() -> str:
    if not _TIDY_LOG.exists():
        return "There's nothing to undo."
    moves = json.loads(_TIDY_LOG.read_text(encoding="utf-8"))
    restored = 0
    for src, dest in reversed(moves):
        if Path(dest).exists() and not Path(src).exists():
            shutil.move(dest, src)
            restored += 1
    _TIDY_LOG.unlink()
    return f"Put {restored} files back."
