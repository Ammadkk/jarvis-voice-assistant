"""Web search and websites (opens your default browser)."""
from __future__ import annotations

import webbrowser
from urllib.parse import quote_plus

from ..sites import DOMAIN_RE, KNOWN_SITES, clean_site
from ..tools import Param, tool


@tool("open_website", "Open a website in the browser, e.g. youtube, gmail, github.com.",
      site=Param("string", "Site name or URL"))
def open_website(site: str) -> str:
    s = clean_site(site)
    if s in KNOWN_SITES:
        url = KNOWN_SITES[s]
    elif DOMAIN_RE.match(s):
        url = s if s.startswith("http") else f"https://{s}"
    else:  # jump straight to the top search result
        url = f"https://duckduckgo.com/?q=%5C{quote_plus(site)}"
    webbrowser.open(url)
    return f"Opening {site}."


@tool("web_search", "Search the web with Google.", query=Param("string", "What to search for"))
def web_search(query: str) -> str:
    webbrowser.open(f"https://www.google.com/search?q={quote_plus(query)}")
    return f"Searching for {query}."


@tool("youtube_search", "Search YouTube for videos or music.", query=Param("string", "What to look for"))
def youtube_search(query: str) -> str:
    webbrowser.open(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
    return f"Searching YouTube for {query}."
