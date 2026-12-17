import copy

import pytest

from jarvis.brain.base import Brain, BrainResult
from jarvis.config import DEFAULTS
from jarvis.core import ctx
from jarvis.skills.keyboard_input import normalize_keys
from jarvis.tools import REGISTRY, Param, ToolCall, coerce_args, execute, ollama_tools, tool


@pytest.fixture(autouse=True)
def _cfg():
    ctx.config = copy.deepcopy(DEFAULTS)
    yield


# --- registry -----------------------------------------------------------------------------
@tool("_test_echo", "Echo for tests.", n=Param("integer", "a number"), flag=Param("boolean", "b", required=False))
def _echo(n, flag=False):
    return f"n={n} flag={flag}"


@tool("_test_danger", "Dangerous test tool.", dangerous=True)
def _danger():
    return "boom"


def test_coerce_string_numbers_and_drops_extras():
    t = REGISTRY["_test_echo"]
    assert coerce_args(t, {"n": "30", "flag": "yes", "junk": 1}) == {"n": 30, "flag": True}
    assert coerce_args(t, {"n": "45%"}) == {"n": 45}
    with pytest.raises(ValueError):
        coerce_args(t, {})
    with pytest.raises(ValueError):
        coerce_args(t, {"n": "loud"})


def test_execute_unknown_and_bad_args():
    assert not execute(ToolCall("no_such_tool", {})).ok
    assert "Bad arguments" in execute(ToolCall("_test_echo", {})).output
    assert execute(ToolCall("_test_echo", {"n": 3})).output == "n=3 flag=False"


def test_dangerous_tools_ask_first():
    ctx.confirm = lambda q: False
    r = execute(ToolCall("_test_danger"))
    assert r.declined and not r.ok
    ctx.confirm = lambda q: True
    assert execute(ToolCall("_test_danger")).output == "boom"


def test_all_real_tools_have_valid_schemas():
    import jarvis.skills  # noqa: F401

    names = [t["function"]["name"] for t in ollama_tools()]
    assert "click_at" not in names  # vision-only
    for expected in ("open_app", "set_volume", "click_element", "set_timer", "find_files", "run_routine"):
        assert expected in names
    for t in ollama_tools():
        params = t["function"]["parameters"]
        assert params["type"] == "object"
        assert set(params["required"]) <= set(params["properties"])


def test_normalize_keys():
    assert normalize_keys("control s") == "ctrl+s"
    assert normalize_keys("Ctrl plus Shift plus T") == "ctrl+shift+t"
    assert normalize_keys("enter") == "enter"
    assert normalize_keys("page down") == "page down"
    assert normalize_keys("windows key") == "windows"


# --- assistant routing / fallback ------------------------------------------------------------
class FakeBrain(Brain):
    def __init__(self, name, results, is_ready=True):
        self.name = name
        self.results = list(results)
        self.calls = []
        self._ready = is_ready

    def ready(self):
        return self._ready

    def run(self, goal, with_screenshot=False):
        self.calls.append((goal, with_screenshot))
        return self.results.pop(0)

    def answer(self, prompt):
        self.calls.append(("answer", prompt))
        return "answered locally"


def make_assistant(local, gemini):
    from jarvis.assistant import Assistant

    return Assistant(copy.deepcopy(DEFAULTS), local=local, gemini=gemini)


def test_rules_do_not_touch_the_llm(monkeypatch):
    local = FakeBrain("local", [])
    gemini = FakeBrain("gemini", [])
    a = make_assistant(local, gemini)
    assert a.handle("what time is it").startswith("It's")
    assert local.calls == [] and gemini.calls == []


def test_unknown_goes_to_local_only():
    local = FakeBrain("local", [BrainResult(True, "Email drafted.")])
    gemini = FakeBrain("gemini", [])
    a = make_assistant(local, gemini)
    assert a.handle("write a poem about tea") == "Email drafted."
    assert len(local.calls) == 1 and gemini.calls == []


def test_local_failing_twice_escalates_to_gemini():
    local = FakeBrain("local", [BrainResult(False, "couldn't find it", failures=2)])
    gemini = FakeBrain("gemini", [BrainResult(True, "Clicked the export icon.")])
    a = make_assistant(local, gemini)
    assert a.handle("export this chart as png") == "Clicked the export icon."
    assert gemini.calls == [("export this chart as png", True)]


def test_gemini_quota_falls_back_gracefully():
    notices = []
    ctx.notify = notices.append
    local = FakeBrain("local", [BrainResult(False, "I couldn't do it.", failures=2)])
    gemini = FakeBrain("gemini", [BrainResult(False, "Gemini's free quota is used up for now.", quota=True)])
    a = make_assistant(local, gemini)
    reply = a.handle("export this chart as png")
    assert "quota" in reply and "I couldn't do it." in reply


def test_vision_uses_gemini_with_screenshot():
    local = FakeBrain("local", [])
    gemini = FakeBrain("gemini", [BrainResult(True, "You're looking at a GitHub page.")])
    a = make_assistant(local, gemini)
    assert a.handle("what's on my screen") == "You're looking at a GitHub page."
    assert gemini.calls == [("what's on my screen", True)]


def test_vision_without_gemini_uses_ocr_and_local(monkeypatch):
    import jarvis.screen.ocr as ocr

    monkeypatch.setattr(ocr, "screen_text", lambda region=None: "Inbox (3)\nMeeting at 4pm")
    local = FakeBrain("local", [])
    a = make_assistant(local, None)
    assert a.handle("what's on my screen") == "answered locally"
    assert "Meeting at 4pm" in local.calls[0][1]


def test_screenshots_never_sent_when_disabled():
    from jarvis.assistant import Assistant

    cfg = copy.deepcopy(DEFAULTS)
    cfg["brain"]["gemini"]["allow_screenshots"] = False
    local = FakeBrain("local", [BrainResult(False, "nope", failures=2)])
    gemini = FakeBrain("gemini", [BrainResult(True, "done")])
    a = Assistant(cfg, local=local, gemini=gemini)
    a.handle("export this chart as png")
    assert gemini.calls == [("export this chart as png", False)]


def test_gemini_usage_counter(tmp_path):
    from jarvis.brain.gemini_brain import UsageCounter

    c = UsageCounter(tmp_path / "u.json", daily_limit=2)
    assert c.take() and c.take() and not c.take()
    assert c.used_today() == 2
