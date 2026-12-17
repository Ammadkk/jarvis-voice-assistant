"""Cloud brain for vision tasks: Gemini API free tier (key from Google AI Studio).

Used only when the screen has to be *seen*, or when the local model fails twice.
Counts its own requests per day so the free quota isn't burned by accident.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time

from ..config import DATA_DIR
from ..core import ctx
from ..tools import REGISTRY, ToolCall, available_tools, execute, json_schema
from .base import SYSTEM_PROMPT, VISION_ADDENDUM, Brain, BrainResult

log = logging.getLogger(__name__)


class UsageCounter:
    def __init__(self, path, daily_limit: int):
        self.path = path
        self.limit = daily_limit
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def used_today(self) -> int:
        return self._load().get(dt.date.today().isoformat(), 0)

    def take(self) -> bool:
        with self._lock:
            data = self._load()
            today = dt.date.today().isoformat()
            used = data.get(today, 0)
            if used >= self.limit:
                return False
            self.path.write_text(json.dumps({today: used + 1}), encoding="utf-8")
            return True


class GeminiBrain(Brain):
    name = "gemini"

    def __init__(self, cfg: dict, client=None):
        g = cfg["brain"]["gemini"]
        self.model = g["model"]
        self.max_steps = cfg["brain"].get("max_steps", 8)
        self.allow_screenshots = bool(g.get("allow_screenshots", True))
        self.max_image_width = int(g.get("max_image_width", 1280))
        self.usage = UsageCounter(DATA_DIR / "gemini_usage.json", int(g.get("daily_limit", 200)))
        self._client = client
        self._api_key = cfg.get("gemini_api_key", "")

    @property
    def client(self):
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def ready(self) -> bool:
        return bool(self._api_key or self._client)

    # --- helpers -----------------------------------------------------------------------
    @staticmethod
    def _declarations():
        from google.genai import types

        decls = []
        fields = getattr(types.FunctionDeclaration, "model_fields", {})
        for t in available_tools(include_vision=True):
            schema = json_schema(t)
            if "parameters_json_schema" in fields:
                decls.append(types.FunctionDeclaration(name=t.name, description=t.description,
                                                       parameters_json_schema=schema))
            else:
                decls.append(types.FunctionDeclaration(name=t.name, description=t.description,
                                                       parameters=_to_schema(schema)))
        return decls

    def _screenshot_parts(self) -> list:
        from google.genai import types

        from ..screen.capture import screenshot_for_model

        jpeg, w, h = screenshot_for_model(self.max_image_width)
        return [types.Part.from_text(text=f"Current screen ({w}x{h} pixels):"),
                types.Part.from_bytes(data=jpeg, mime_type="image/jpeg")]

    def _generate(self, contents, config):
        from google.genai import errors

        if not self.usage.take():
            raise QuotaError(f"I've used today's Gemini limit of {self.usage.limit} requests.")
        try:
            return self.client.models.generate_content(model=self.model, contents=contents, config=config)
        except errors.APIError as exc:
            if getattr(exc, "code", None) == 429:
                raise QuotaError("Gemini's free quota is used up for now.") from exc
            raise

    # --- main loop -----------------------------------------------------------------------
    def run(self, goal: str, with_screenshot: bool = False) -> BrainResult:
        from google.genai import errors, types

        if not self.ready():
            return BrainResult(False, "No Gemini API key is set.")
        see = with_screenshot and self.allow_screenshots
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT + (VISION_ADDENDUM if see else ""),
            tools=[types.Tool(function_declarations=self._declarations())],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.2,
        )
        parts = [types.Part.from_text(text=goal)]
        if see:
            parts += self._screenshot_parts()
        contents = [types.Content(role="user", parts=parts)]
        failures, actions, last_output = 0, [], ""
        for _step in range(self.max_steps):
            ctx.check_abort()
            try:
                resp = self._generate(contents, config)
            except QuotaError as exc:
                return BrainResult(False, str(exc), failures, quota=True, actions=actions)
            except errors.APIError as exc:
                log.warning("gemini error: %s", exc)
                last = contents[-1]
                if getattr(exc, "code", None) == 400 and len(contents) > 1 and any(p.inline_data for p in last.parts or []):
                    # Some models refuse images mixed with function responses: drop them and carry on blind.
                    last.parts = [p for p in last.parts if not p.inline_data and not (p.text or "").startswith("Current screen")]
                    see = False
                    continue
                return BrainResult(False, f"Gemini returned an error: {getattr(exc, 'message', exc)}", failures, actions=actions)
            except Exception as exc:  # network etc.
                log.warning("gemini request failed", exc_info=True)
                return BrainResult(False, f"I couldn't reach Gemini: {exc}", failures, actions=actions)
            calls = resp.function_calls or []
            if not calls:
                text = (resp.text or "").strip() if resp.candidates else ""
                return BrainResult(True, text or last_output or "Done.", failures, actions=actions)
            contents.append(resp.candidates[0].content)
            reply_parts, acted_on_ui = [], False
            for fc in calls:
                result = execute(ToolCall(fc.name, dict(fc.args or {})))
                actions.append(f"{fc.name}({dict(fc.args or {})}) -> {result.output[:80]}")
                if result.declined:
                    return BrainResult(True, "Okay, I won't do that.", failures, actions=actions)
                if not result.ok:
                    failures += 1
                last_output = result.output
                t = REGISTRY.get(fc.name)
                acted_on_ui |= bool(t and t.ui)
                reply_parts.append(types.Part.from_function_response(name=fc.name, response={"result": result.output[:2000]}))
            if see and acted_on_ui:
                time.sleep(0.7)  # let the UI settle before looking again
                reply_parts += self._screenshot_parts()
            contents.append(types.Content(role="user", parts=reply_parts))
            if failures >= 3:
                return BrainResult(False, last_output, failures, actions=actions)
        return BrainResult(False, "That took too many steps, so I stopped.", failures, actions=actions)

    def answer(self, prompt: str) -> str:
        res = self._generate(prompt, None)
        return (res.text or "").strip()


class QuotaError(Exception):
    pass


def _to_schema(schema: dict):
    """JSON-schema dict -> google.genai types.Schema (for older SDKs without parameters_json_schema)."""
    from google.genai import types

    kwargs = {"type": schema.get("type", "string").upper()}
    if "description" in schema:
        kwargs["description"] = schema["description"]
    if "enum" in schema:
        kwargs["enum"] = schema["enum"]
    if schema.get("properties"):
        kwargs["properties"] = {k: _to_schema(v) for k, v in schema["properties"].items()}
    if schema.get("required"):
        kwargs["required"] = schema["required"]
    return types.Schema(**kwargs)
