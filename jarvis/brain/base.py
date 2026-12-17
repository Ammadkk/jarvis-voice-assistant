"""Common pieces for the AI brains."""
from __future__ import annotations

from dataclasses import dataclass, field

SYSTEM_PROMPT = """You are Jarvis, a voice assistant that controls the user's Windows PC by calling tools.
Rules:
- To do anything on the computer, call a tool. Never claim an action happened unless a tool did it.
- To click something in the current window, call click_element with its visible label. If that fails,
  call list_ui_elements to see the exact labels, then try again.
- When a later step depends on an earlier result, do one step at a time.
- When the task is done, reply with ONE short sentence that will be spoken aloud. No markdown, no lists.
- If the user only asks a question or chats, answer briefly without tools.
- If a tool reports an error you can't fix, say so briefly."""

VISION_ADDENDUM = """
You can also see screenshots of the user's screen. Prefer click_element with a visible label; use click_at
with screenshot pixel coordinates only when an element has no readable label. After each action you
receive a fresh screenshot to check the result."""


@dataclass
class BrainResult:
    ok: bool
    text: str
    failures: int = 0
    quota: bool = False  # Gemini free quota used up / rate limited
    actions: list[str] = field(default_factory=list)


class Brain:
    name = "brain"

    def ready(self) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    def run(self, goal: str, with_screenshot: bool = False) -> BrainResult:  # pragma: no cover
        raise NotImplementedError

    def answer(self, prompt: str) -> str:  # pragma: no cover
        """Plain question, no tools."""
        raise NotImplementedError
