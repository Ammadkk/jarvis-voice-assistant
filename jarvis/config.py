"""Configuration loading: defaults < config.yaml < environment (.env)."""
from __future__ import annotations

import copy
import logging
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
LOG_DIR = ROOT / "logs"

DEFAULTS: dict = {
    "assistant_name": "Jarvis",
    "hotkeys": {
        "listen": "ctrl+alt+j",   # press to talk (stops by itself when you go quiet)
        "type": "ctrl+alt+k",     # focus the text box in the overlay
        "abort": "esc",           # stop whatever Jarvis is doing
    },
    "wake_word": {"enabled": False, "model": "hey_jarvis", "threshold": 0.5},
    "stt": {
        "model": "onnx-community/whisper-small.en",  # onnx-asr model name or Hugging Face repo
        "quantization": "int8",
        "language": "en",
        "vad": "silero",          # "silero" (neural voice detector) or "energy" (loudness)
        "silence_seconds": 1.5,
        "max_seconds": 15,
    },
    "tts": {"enabled": True, "rate": 1, "voice": ""},  # rate -10..10, voice = name substring
    "brain": {
        "max_steps": 8,
        "local": {
            "enabled": True,
            "host": "http://localhost:11434",
            "model": "qwen2.5:3b",
            "fallback_model": "llama3.2:3b",
            "keep_alive": "2h",
            "timeout": 120,
            "num_ctx": 4096,
        },
        "gemini": {
            "enabled": True,
            "model": "gemini-flash-lite-latest",
            "daily_limit": 200,
            "allow_screenshots": True,
            "max_image_width": 1280,
        },
    },
    "safety": {"confirm_dangerous": True, "abort_on_mouse_move": True},
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | os.PathLike | None = None) -> dict:
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    path = Path(path) if path else ROOT / "config.yaml"
    user_cfg = {}
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            user_cfg = yaml.safe_load(fh) or {}
    cfg = _deep_merge(DEFAULTS, user_cfg)
    cfg["gemini_api_key"] = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    DATA_DIR.mkdir(exist_ok=True)
    LOG_DIR.mkdir(exist_ok=True)
    return cfg


def setup_logging(level: int = logging.INFO) -> None:
    LOG_DIR.mkdir(exist_ok=True)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(LOG_DIR / "jarvis.log", encoding="utf-8")],
    )
