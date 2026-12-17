import pytest

from jarvis.router import normalize, parse_number, route


def one(text, routines=None):
    r = route(text, routines)
    assert r.kind == "tools", f"{text!r} -> {r.kind}"
    assert len(r.calls) == 1, r.calls
    return r.calls[0].name, r.calls[0].args


@pytest.mark.parametrize("text, name, args", [
    ("open notepad", "open_app", {"name": "notepad"}),
    ("Jarvis, could you please open Spotify?", "open_app", {"name": "spotify"}),
    ("launch the calculator app", "open_app", {"name": "calculator"}),
    ("open youtube", "open_website", {"site": "youtube"}),
    ("open github.com", "open_website", {"site": "github.com"}),
    ("open the file menu", "click_element", {"name": "file"}),
    ("close chrome", "close_app", {"name": "chrome"}),
    ("close all chrome windows", "close_app", {"name": "chrome"}),
    ("switch to slack", "switch_to_app", {"name": "slack"}),
    ("volume 30", "set_volume", {"level": 30}),
    ("set the volume to fifty percent", "set_volume", {"level": 50}),
    ("turn it up", "change_volume", {"delta": 10}),
    ("quieter", "change_volume", {"delta": -10}),
    ("mute", "mute", {"on": True}),
    ("unmute the sound", "mute", {"on": False}),
    ("brightness 70", "set_brightness", {"level": 70}),
    ("dim the screen", "change_brightness", {"delta": -20}),
    ("pause the music", "media_control", {"action": "play_pause"}),
    ("next song", "media_control", {"action": "next"}),
    ("play lofi beats on youtube", "youtube_search", {"query": "lofi beats"}),
    ("search for best pizza near me", "web_search", {"query": "best pizza near me"}),
    ("what's the weather", "web_search", {"query": "weather"}),
    ("lock the computer", "lock_pc", {}),
    ("shut down", "shutdown_pc", {}),
    ("cancel shutdown", "cancel_shutdown", {}),
    ("take a screenshot", "take_screenshot", {}),
    ("minimize this window", "window_action", {"action": "minimize"}),
    ("snap left", "window_action", {"action": "snap_left"}),
    ("move this window to the other monitor", "window_action", {"action": "next_monitor"}),
    ("show desktop", "window_action", {"action": "show_desktop"}),
    ("close this tab", "press_keys", {"keys": "ctrl+w"}),
    ("set a timer for 5 minutes", "set_timer", {"minutes": 5}),
    ("timer for thirty seconds", "set_timer", {"minutes": 0.5}),
    ("10 minute timer", "set_timer", {"minutes": 10}),
    ("set a timer for two and a half hours", "set_timer", {"minutes": 150}),
    ("remind me to call mom in 20 minutes", "set_reminder", {"text": "call mom", "minutes": 20}),
    ("remind me in an hour to stretch", "set_reminder", {"text": "stretch", "minutes": 60}),
    ("remind me to join the standup at 9:30am", "remind_at", {"text": "join the standup", "time": "9:30am"}),
    ("cancel all timers", "cancel_timers", {}),
    ("what time is it", "tell_time", {}),
    ("what's the date", "tell_date", {}),
    ("how much battery do I have", "battery_status", {}),
    ("type Hello, World!", "type_text", {"text": "Hello, World!"}),
    ("press enter", "press_keys", {"keys": "enter"}),
    ("press control s", "press_keys", {"keys": "control s"}),
    ("press the save button", "click_element", {"name": "save"}),
    ("click send", "click_element", {"name": "send"}),
    ("click on the downloads tab", "click_element", {"name": "downloads"}),
    ("select all", "press_keys", {"keys": "ctrl+a"}),
    ("save", "press_keys", {"keys": "ctrl+s"}),
    ("undo", "press_keys", {"keys": "ctrl+z"}),
    ("scroll down", "press_keys", {"keys": "page down"}),
    ("open my downloads folder", "open_folder", {"folder": "downloads"}),
    ("find files called invoice", "find_files", {"query": "invoice"}),
    ("find my resume pdf", "find_files", {"query": "resume"}),
    ("open the second one", "open_search_result", {"number": 2}),
    ("open result 3", "open_search_result", {"number": 3}),
    ("tidy up my downloads", "tidy_downloads", {}),
    ("undo tidy", "undo_tidy_downloads", {}),
    ("open wifi settings", "open_settings", {"page": "wifi"}),
    ("read my clipboard", "read_clipboard", {}),
    # speech-to-text quirks: a pause becomes "?" mid-sentence, people add "for me"
    ("Can you open? Notepad for me.", "open_app", {"name": "notepad"}),
    ("can you open notepad for me please", "open_app", {"name": "notepad"}),
    ("Set a timer. For 10 minutes.", "set_timer", {"minutes": 10.0}),
])
def test_single_commands(text, name, args):
    assert one(text) == (name, args)


def test_routines():
    names = ["work mode", "good night"]
    assert one("work mode", names) == ("run_routine", {"name": "work mode"})
    assert one("start work mode", names) == ("run_routine", {"name": "work mode"})
    assert one("activate work", names) == ("run_routine", {"name": "work mode"})
    assert one("good night", names) == ("run_routine", {"name": "good night"})


def test_compound_commands():
    r = route("open notepad and type hello, how are you?")
    assert r.kind == "tools"
    assert [(c.name, c.args) for c in r.calls] == [
        ("open_app", {"name": "notepad"}), ("type_text", {"text": "hello, how are you?"})]
    r = route("mute and lock the computer")
    assert [c.name for c in r.calls] == ["mute", "lock_pc"]


def test_and_inside_a_single_command_is_kept():
    assert one("search for salt and pepper") == ("web_search", {"query": "salt and pepper"})


@pytest.mark.parametrize("text", [
    "what's on my screen", "describe the screen", "what am I looking at", "read this screen to me",
    "what's this error",
])
def test_vision_route(text):
    assert route(text).kind == "vision"


@pytest.mark.parametrize("text", [
    "write an email to my boss saying I'm sick",
    "make it quieter and open my last excel file",
    "what is the capital of france",
    "close all chrome windows and set a 5 minute timer except keep gmail",
])
def test_unknown_goes_to_brain(text):
    assert route(text).kind == "brain"


def test_helpers():
    assert parse_number("thirty five") == 35
    assert parse_number("a hundred") == 100
    assert parse_number("50%") == 50
    assert parse_number("loud") is None
    assert normalize("Hey Jarvis, please Open Notepad!") == "open notepad"
