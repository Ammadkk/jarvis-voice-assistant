"""Known website names (pure data, used by the router and the web skill)."""
from __future__ import annotations

import re

KNOWN_SITES = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "github": "https://github.com", "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
    "gemini": "https://gemini.google.com", "linkedin": "https://www.linkedin.com", "netflix": "https://www.netflix.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com", "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com", "google docs": "https://docs.google.com", "calendar": "https://calendar.google.com",
    "google calendar": "https://calendar.google.com", "twitter": "https://x.com",
    "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com", "reddit": "https://www.reddit.com",
    "amazon": "https://www.amazon.com", "wikipedia": "https://www.wikipedia.org", "whatsapp web": "https://web.whatsapp.com",
    "stack overflow": "https://stackoverflow.com", "notion": "https://www.notion.so", "figma": "https://www.figma.com",
    "outlook web": "https://outlook.live.com", "news": "https://news.google.com",
}

DOMAIN_RE = re.compile(r"^(https?://)?([\w-]+\.)+[a-z]{2,}(/\S*)?$", re.I)


def clean_site(text: str) -> str:
    return (text.lower().strip().removesuffix(" website").removesuffix(" site")
            .replace(" dot ", ".").strip())


def looks_like_site(text: str) -> bool:
    s = clean_site(text)
    return s in KNOWN_SITES or bool(DOMAIN_RE.match(s))
