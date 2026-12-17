import numpy as np
import pytest

from jarvis.voice.stt import (
    FRAME,
    FRAME_SECONDS,
    SAMPLE_RATE,
    Endpointer,
    SpeechToText,
    VoiceDetector,
    clean_transcript,
)


def frames(seconds: float) -> int:
    return round(seconds / FRAME_SECONDS)


def run(ep: Endpointer, pattern: list[tuple[bool, float]]) -> int | None:
    """Feed (is_speech, seconds) segments; return the frame index where it stopped, or None."""
    for speech, secs in pattern:
        for _ in range(frames(secs)):
            if ep.push(speech):
                return ep.n
    return None


@pytest.mark.parametrize("text, expected", [
    ("battery battery", "battery"),
    ("Hello Jarvis. Hello Jarvis.", "Hello Jarvis"),
    ("Can you open notepad for me?", "Can you open notepad for me?"),
    ("open notepad and type notepad", "open notepad and type notepad"),
    ("Thank you.", ""),
    ("  you ", ""),
])
def test_clean_transcript(text, expected):
    assert clean_transcript(text) == expected


def test_pause_mid_sentence_does_not_end_recording():
    ep = Endpointer(silence_seconds=1.5, max_seconds=15)
    stopped = run(ep, [(False, 0.3), (True, 0.8), (False, 1.0), (True, 0.8)])
    assert stopped is None and ep.started


def test_stops_after_silence_following_speech():
    ep = Endpointer(silence_seconds=1.5, max_seconds=15)
    stopped = run(ep, [(False, 0.3), (True, 1.0), (False, 3.0)])
    assert stopped is not None
    silence_heard = (stopped - 1 - ep.last_speech) * FRAME_SECONDS
    assert 1.4 <= silence_heard <= 1.6


def test_beep_at_start_is_ignored():
    ep = Endpointer(silence_seconds=1.5, max_seconds=15)
    run(ep, [(True, 0.096)])  # a blip inside the ignore window
    assert not ep.started


def test_short_click_does_not_count_as_speech():
    ep = Endpointer(silence_seconds=1.5, max_seconds=15)
    run(ep, [(False, 0.5), (True, 0.032), (False, 0.5)])
    assert not ep.started


def test_gives_up_when_nothing_is_said():
    ep = Endpointer(silence_seconds=1.5, max_seconds=15)
    stopped = run(ep, [(False, 10)])
    assert stopped is not None and not ep.started
    assert stopped * FRAME_SECONDS == pytest.approx(6.0, abs=0.05)


def test_max_length():
    ep = Endpointer(silence_seconds=1.5, max_seconds=3)
    stopped = run(ep, [(True, 10)])
    assert stopped * FRAME_SECONDS == pytest.approx(3.0, abs=0.05)


def test_trim_keeps_speech_with_padding():
    ep = Endpointer(silence_seconds=1.5, max_seconds=15)
    run(ep, [(False, 1.0), (True, 1.0), (False, 3.0)])
    audio = np.zeros(ep.n * FRAME, dtype=np.float32)
    trimmed = ep.trim(audio)
    assert trimmed.size / SAMPLE_RATE == pytest.approx(1.0 + 0.3 + 0.3, abs=0.1)


def test_energy_fallback_detects_speech_after_immediate_start():
    det = VoiceDetector(use_silero=False)
    rng = np.random.default_rng(0)
    quiet = lambda: rng.normal(0, 0.002, FRAME).astype(np.float32)  # noqa: E731
    loud = lambda: rng.normal(0, 0.1, FRAME).astype(np.float32)  # noqa: E731
    # talking straight after the beep: the capped threshold still counts it as speech
    assert all([det.is_speech(loud()) for _ in range(5)])
    verdicts_quiet = [det.is_speech(quiet()) for _ in range(20)]
    verdicts_loud = [det.is_speech(loud()) for _ in range(20)]
    assert not any(verdicts_quiet[5:])
    assert all(verdicts_loud)


def test_english_only_model_gets_no_language_option():
    calls = {}

    class FakeModel:
        def recognize(self, audio, sample_rate, **kw):
            calls.update(kw)
            return "open notepad"

    for name, expect_lang in [("onnx-community/whisper-small.en", False), ("whisper-base", True)]:
        calls.clear()
        stt = SpeechToText({"stt": {"model": name, "language": "en"}})
        stt._model = FakeModel()
        assert stt.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32)) == "open notepad"
        assert ("language" in calls) == expect_lang
