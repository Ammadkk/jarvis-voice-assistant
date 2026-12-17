"""Local brain: a small tool-calling model served by Ollama (free, offline, private)."""
from __future__ import annotations

import json
import logging
import re
import time

import requests

from ..core import ctx
from ..tools import REGISTRY, ToolCall, execute, ollama_tools
from .base import SYSTEM_PROMPT, Brain, BrainResult

log = logging.getLogger(__name__)


class OllamaBrain(Brain):
    name = "local"

    def __init__(self, cfg: dict):
        local = cfg["brain"]["local"]
        self.host = local["host"].rstrip("/")
        self.wanted = [local["model"], local.get("fallback_model") or ""]
        self.timeout = local.get("timeout", 120)
        self.num_ctx = local.get("num_ctx", 4096)
        self.keep_alive = local.get("keep_alive", "2h")
        self.max_steps = cfg["brain"].get("max_steps", 8)
        self.model: str | None = None

    # --- plumbing -------------------------------------------------------------------
    def _pick_model(self) -> str | None:
        try:
            tags = requests.get(f"{self.host}/api/tags", timeout=5).json().get("models", [])
        except requests.RequestException:
            return None
        names = {m["name"] for m in tags} | {m["name"].removesuffix(":latest") for m in tags}
        for want in self.wanted:
            if want and want in names:
                return want
        return None

    def ready(self) -> bool:
        if self.model is None:
            self.model = self._pick_model()
        return self.model is not None

    def _chat(self, messages: list[dict], tools: bool = True) -> dict:
        body = {
            "model": self.model, "messages": messages, "stream": False, "keep_alive": self.keep_alive,
            "options": {"temperature": 0.1, "num_ctx": self.num_ctx},
        }
        if tools:
            body["tools"] = ollama_tools()
        started = time.perf_counter()
        r = requests.post(f"{self.host}/api/chat", json=body, timeout=self.timeout)
        r.raise_for_status()
        msg = r.json()["message"]
        log.info("ollama %s turn in %.1fs", self.model, time.perf_counter() - started)
        return msg

    def warm_up(self) -> None:
        """Load the model and cache the long system+tools prompt, so the first real command is faster."""
        if not self.ready():
            return
        try:
            self._chat([{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "hello"}])
        except requests.RequestException:
            log.warning("ollama warm-up failed", exc_info=True)

    @staticmethod
    def _inline_calls(text: str) -> list[dict]:
        """Small models sometimes write the tool call as JSON text instead of using tool_calls."""
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except ValueError:
            return []
        items = data if isinstance(data, list) else [data]
        calls = []
        for item in items:
            if isinstance(item, dict) and item.get("name") in REGISTRY:
                args = item.get("parameters", item.get("arguments", {})) or {}
                calls.append({"function": {"name": item["name"], "arguments": args}})
        return calls

    # --- main loop -------------------------------------------------------------------
    def run(self, goal: str, with_screenshot: bool = False) -> BrainResult:
        if not self.ready():
            return BrainResult(False, "The local model isn't available. Is Ollama running?", failures=2)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": goal}]
        failures, actions, last_output = 0, [], ""
        seen_calls: dict[str, int] = {}
        for _step in range(self.max_steps):
            ctx.check_abort()
            try:
                msg = self._chat(messages)
            except requests.RequestException as exc:
                return BrainResult(False, f"The local model failed: {exc}", failures=2, actions=actions)
            calls = msg.get("tool_calls") or []
            content = (msg.get("content") or "").strip()
            if not calls:
                calls = self._inline_calls(content)
                if calls:
                    content = ""
            messages.append({"role": "assistant", "content": content, **({"tool_calls": calls} if calls else {})})
            if not calls:
                return BrainResult(True, content or last_output or "Done.", failures, actions=actions)
            for call in calls:
                fn = call.get("function", {})
                name = fn.get("name", "")
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                key = f"{name}:{json.dumps(args, sort_keys=True)}"
                seen_calls[key] = seen_calls.get(key, 0) + 1
                if seen_calls[key] > 2:  # stuck repeating itself
                    return BrainResult(failures == 0, last_output or "I got stuck.", failures, actions=actions)
                result = execute(ToolCall(name, args))
                actions.append(f"{name}({args}) -> {result.output[:80]}")
                if result.declined:
                    return BrainResult(True, "Okay, I won't do that.", failures, actions=actions)
                if not result.ok:
                    failures += 1
                last_output = result.output
                messages.append({"role": "tool", "content": result.output[:1500], "tool_name": name})
                if failures >= 2:
                    return BrainResult(False, result.output, failures, actions=actions)
        return BrainResult(False, "That took too many steps, so I stopped.", failures, actions=actions)

    def answer(self, prompt: str) -> str:
        if not self.ready():
            return "The local model isn't available."
        msg = self._chat([{"role": "system", "content": "You are Jarvis. Answer in one or two short spoken sentences."},
                          {"role": "user", "content": prompt}], tools=False)
        return (msg.get("content") or "").strip()
