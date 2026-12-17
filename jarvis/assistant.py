"""Decides who handles a request: rules (instant) -> local Llama -> Gemini (vision / failure only)."""
from __future__ import annotations

import logging
import time

from . import skills  # noqa: F401  (registers all tools)
from .brain.base import Brain, BrainResult
from .core import AbortedError, ctx
from .router import route
from .skills.routines import routine_names
from .tools import execute

log = logging.getLogger(__name__)


class Assistant:
    def __init__(self, cfg: dict, local: Brain | None = None, gemini: Brain | None = None):
        self.cfg = cfg
        brain_cfg = cfg["brain"]
        if local is None and brain_cfg["local"].get("enabled", True):
            from .brain.ollama_brain import OllamaBrain

            local = OllamaBrain(cfg)
        if gemini is None and brain_cfg["gemini"].get("enabled", True) and cfg.get("gemini_api_key"):
            from .brain.gemini_brain import GeminiBrain

            gemini = GeminiBrain(cfg)
        self.local = local
        self.gemini = gemini

    @property
    def allow_screenshots(self) -> bool:
        return bool(self.cfg["brain"]["gemini"].get("allow_screenshots", True))

    def handle(self, text: str) -> str:
        text = (text or "").strip()
        if not text:
            return ""
        started = time.perf_counter()
        r = route(text, routine_names())
        log.info("heard %r -> route %s %s", text, r.kind, [(c.name, c.args) for c in r.calls])
        ctx.start_task(watch_mouse=r.kind != "tools")
        try:
            if r.kind == "tools":
                reply = self._run_rules(text, r.calls)
            elif r.kind == "vision":
                reply = self._vision(text)
            else:
                reply = self._think(text)
        except AbortedError as exc:
            reply = str(exc)
        finally:
            ctx.end_task()
        log.info("reply in %.2fs (%s): %s", time.perf_counter() - started, r.kind, reply[:200])
        return reply

    # --- paths ------------------------------------------------------------------------------
    def _run_rules(self, text: str, calls) -> str:
        outputs = []
        for call in calls:
            result = execute(call)
            if result.declined:
                return "Okay, I won't do that."
            if not result.ok:
                # A rule matched but the action failed (e.g. unknown app): let the AI have a go.
                if self._brain_available() and call.name in ("open_app", "click_element", "click_text", "switch_to_app"):
                    log.info("rule %s failed (%s); asking the brain", call.name, result.output)
                    return self._think(text)
                return result.output
            outputs.append(result.output)
        return " ".join(outputs)

    def _brain_available(self) -> bool:
        return bool((self.local and self.local.ready()) or (self.gemini and self.gemini.ready()))

    def _think(self, text: str) -> str:
        res: BrainResult | None = None
        if self.local and self.local.ready():
            ctx.status("thinking")
            res = self._safe_run(self.local, text, False)
            if res.ok:
                return res.text
            log.info("local brain failed (%d failures): %s", res.failures, res.text)
        if self.gemini and self.gemini.ready() and (res is None or res.failures >= 2):
            if res is not None:
                ctx.notify("Let me ask Gemini.")
            ctx.status("thinking (Gemini)")
            g = self._safe_run(self.gemini, text, self.allow_screenshots)
            if g.ok:
                return g.text
            if g.quota and res is not None:
                return f"{g.text} {res.text}"
            return g.text
        if res is not None:
            return res.text
        return ("I don't know how to do that yet, and no AI brain is available. "
                "Start Ollama, or add a free Gemini key to the .env file.")

    def _vision(self, text: str) -> str:
        if self.gemini and self.gemini.ready() and self.allow_screenshots:
            ctx.status("looking (Gemini)")
            g = self._safe_run(self.gemini, text, True)
            if g.ok:
                return g.text
            if g.quota:
                ctx.notify(g.text + " I'll read the screen locally instead.")
            else:
                log.info("gemini vision failed: %s", g.text)
        # Free fallback: Windows OCR + local model
        from .screen.ocr import screen_text

        ctx.status("reading the screen")
        visible = screen_text()[:3000]
        if not visible.strip():
            return "I can't make out any text on the screen."
        if self.local and self.local.ready():
            try:
                return self.local.answer(
                    f"The user asked: {text}\n\nThis is the text visible on their screen (from OCR, "
                    f"layout lost):\n{visible}\n\nAnswer the user's question briefly.")
            except Exception as exc:
                log.warning("local answer failed: %s", exc)
        return "Here's the text I can see: " + visible[:400]

    @staticmethod
    def _safe_run(brain: Brain, text: str, with_screenshot: bool) -> BrainResult:
        try:
            return brain.run(text, with_screenshot=with_screenshot)
        except AbortedError:
            raise
        except Exception as exc:
            log.exception("%s brain crashed", brain.name)
            return BrainResult(False, f"The {brain.name} brain hit an error: {exc}", failures=2)
