"""Gemini loop tested with a fake client that returns real google-genai response objects (no key needed)."""
import copy

import pytest
from google.genai import errors, types

import jarvis.skills  # noqa: F401
from jarvis.brain import gemini_brain
from jarvis.brain.gemini_brain import GeminiBrain
from jarvis.config import DEFAULTS
from jarvis.core import ctx


def response_with_call(name, args):
    return types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=[types.Part.from_function_call(name=name, args=args)]))])


def response_with_text(text):
    return types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=[types.Part.from_text(text=text)]))])


class FakeModels:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def generate_content(self, model, contents, config):
        self.requests.append(copy.deepcopy(contents))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeClient:
    def __init__(self, responses):
        self.models = FakeModels(responses)


@pytest.fixture
def brain(tmp_path, monkeypatch):
    ctx.config = copy.deepcopy(DEFAULTS)
    monkeypatch.setattr(gemini_brain, "DATA_DIR", tmp_path)
    monkeypatch.setattr(GeminiBrain, "_screenshot_parts",
                        lambda self: [types.Part.from_text(text="Current screen (10x10 pixels):"),
                                      types.Part.from_bytes(data=b"\xff\xd8fakejpeg", mime_type="image/jpeg")])

    def make(responses, **cfg_over):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["brain"]["gemini"].update(cfg_over)
        return GeminiBrain(cfg, client=FakeClient(responses))

    return make


def test_tool_call_then_answer(brain):
    b = brain([response_with_call("tell_time", {}), response_with_text("It is evening.")])
    res = b.run("what time is it", with_screenshot=False)
    assert res.ok and res.text == "It is evening."
    second_request = b.client.models.requests[1]
    fn_part = second_request[-1].parts[0]
    assert fn_part.function_response.name == "tell_time"
    assert "It's" in fn_part.function_response.response["result"]


def test_screenshot_sent_first_and_after_ui_actions(brain, monkeypatch):
    from jarvis.tools import REGISTRY

    monkeypatch.setattr(REGISTRY["press_keys"], "func", lambda keys: f"Pressed {keys}.")
    monkeypatch.setattr("jarvis.tools._restore_focus", lambda: None)
    monkeypatch.setattr("time.sleep", lambda s: None)
    b = brain([response_with_call("press_keys", {"keys": "enter"}), response_with_text("Done.")])
    res = b.run("press enter for me", with_screenshot=True)
    assert res.ok
    first, second = b.client.models.requests
    assert any(p.inline_data for p in first[0].parts)      # screenshot with the goal
    assert any(p.inline_data for p in second[-1].parts)    # fresh screenshot after the UI action


def test_screenshots_disabled_in_config(brain):
    b = brain([response_with_text("ok")], allow_screenshots=False)
    b.run("what's on my screen", with_screenshot=True)
    assert not any(p.inline_data for p in b.client.models.requests[0][0].parts)


def test_429_reports_quota(brain):
    err = errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    b = brain([err])
    res = b.run("hello")
    assert not res.ok and res.quota


def test_daily_limit_stops_before_calling(brain):
    b = brain([response_with_text("never")], daily_limit=0)
    res = b.run("hello")
    assert res.quota and b.client.models.requests == []


def test_declarations_build_with_real_sdk():
    decls = GeminiBrain._declarations()
    names = {d.name for d in decls}
    assert {"click_at", "open_app", "set_volume"} <= names
