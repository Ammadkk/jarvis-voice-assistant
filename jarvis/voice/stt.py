"""Microphone recording (stops when you finish speaking) + offline speech-to-text.

End of speech is detected with Silero VAD, a small neural voice detector (~2 MB, <1 ms per
32 ms frame). If it can't be loaded, a simple loudness check is used instead.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME = 512                      # 32 ms at 16 kHz: the window size Silero VAD expects
FRAME_SECONDS = FRAME / SAMPLE_RATE
IGNORE_SECONDS = 0.1             # skip the tail of the start beep
MIN_SPEECH_SECONDS = 0.1         # this much voice in a row counts as "started talking"
NO_SPEECH_TIMEOUT = 6.0          # give up if nothing is said for this long
PAD_SECONDS = 0.3                # audio kept before/after the speech when trimming

_HF_ENV = {"HF_HUB_DISABLE_SYMLINKS_WARNING": "1", "HF_HUB_DISABLE_PROGRESS_BARS": "1"}


def _quiet_hf() -> None:
    for k, v in _HF_ENV.items():
        os.environ.setdefault(k, v)


# --- voice detection -------------------------------------------------------------------------
class SileroVad:
    """Streaming Silero VAD: feed 512-sample frames, get a speech probability for each."""

    REPO, FILE = "istupakov/silero-vad-onnx", "silero_vad.onnx"
    CONTEXT = 64

    def __init__(self) -> None:
        _quiet_hf()
        import onnxruntime
        from huggingface_hub import hf_hub_download

        try:
            path = hf_hub_download(self.REPO, self.FILE, local_files_only=True)
        except Exception:
            path = hf_hub_download(self.REPO, self.FILE)  # first run: ~2 MB download
        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        self._sess = onnxruntime.InferenceSession(path, opts, providers=["CPUExecutionProvider"])
        self._sr = np.array(SAMPLE_RATE, dtype=np.int64)
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, self.CONTEXT), dtype=np.float32)

    def prob(self, frame: np.ndarray) -> float:
        x = frame.reshape(1, -1).astype(np.float32)
        out, self._state = self._sess.run(
            ["output", "stateN"],
            {"input": np.concatenate((self._context, x), axis=1), "state": self._state, "sr": self._sr},
        )
        self._context = x[:, -self.CONTEXT:]
        return float(out[0, 0])


class VoiceDetector:
    """Says whether each frame is speech. Silero with hysteresis, or a loudness fallback."""

    ON, OFF = 0.5, 0.35  # start counting speech above ON, keep counting it until below OFF

    def __init__(self, use_silero: bool = True):
        self.silero: SileroVad | None = None
        if use_silero:
            try:
                self.silero = SileroVad()
            except Exception as exc:
                log.warning("Silero VAD unavailable, using loudness detection: %s", exc)
        self.reset()

    @property
    def kind(self) -> str:
        return "silero" if self.silero else "energy"

    def reset(self) -> None:
        self._in_speech = False
        self._noise: list[float] = []
        if self.silero:
            self.silero.reset()

    def is_speech(self, frame: np.ndarray) -> bool:
        if self.silero:
            p = self.silero.prob(frame)
            self._in_speech = p > (self.OFF if self._in_speech else self.ON)
            return self._in_speech
        # Fallback: louder than the quietest recent frames. Using the minimum (not the median)
        # keeps the noise estimate right even when you start talking straight after the beep.
        rms = float(np.sqrt(np.mean(frame * frame)) + 1e-9)
        self._noise.append(rms)
        floor = min(self._noise[-60:])
        threshold = min(max(0.012, floor * 3.0), 0.04)
        return rms > threshold


class Endpointer:
    """Decides when an utterance has ended, one frame at a time (no audio I/O, easy to test)."""

    def __init__(self, silence_seconds: float, max_seconds: float):
        self.silence_frames = max(1, round(silence_seconds / FRAME_SECONDS))
        self.max_frames = round(max_seconds / FRAME_SECONDS)
        self.ignore_frames = round(IGNORE_SECONDS / FRAME_SECONDS)
        self.min_speech_frames = max(1, round(MIN_SPEECH_SECONDS / FRAME_SECONDS))
        self.no_speech_frames = round(NO_SPEECH_TIMEOUT / FRAME_SECONDS)
        self.n = 0
        self.started = False
        self.first_speech = -1   # frame index where speech began
        self.last_speech = -1    # last frame index that was speech
        self._run = 0

    def push(self, speech: bool) -> bool:
        """Record one frame's verdict; return True when recording should stop."""
        i = self.n
        self.n += 1
        if i < self.ignore_frames:
            speech = False
        if speech:
            self._run += 1
            self.last_speech = i
            if not self.started and self._run >= self.min_speech_frames:
                self.started = True
                self.first_speech = i - self._run + 1
        else:
            self._run = 0
        if self.started and i - self.last_speech >= self.silence_frames:
            return True
        if not self.started and self.n >= self.no_speech_frames:
            return True
        return self.n >= self.max_frames

    def trim(self, audio: np.ndarray) -> np.ndarray:
        """Cut the audio down to the speech plus a little padding."""
        if not self.started:
            return audio
        pad = round(PAD_SECONDS / FRAME_SECONDS)
        start = max(0, self.first_speech - pad) * FRAME
        end = min(self.n, self.last_speech + 1 + pad) * FRAME
        return audio[start:end]


class Recorder:
    def __init__(self, cfg: dict):
        stt = cfg.get("stt", {})
        self.silence_seconds = float(stt.get("silence_seconds", 1.5))
        self.max_seconds = float(stt.get("max_seconds", 15))
        self.use_silero = str(stt.get("vad", "silero")).lower() == "silero"
        self._detector: VoiceDetector | None = None
        self._stop = threading.Event()
        self.recording = False

    def load(self) -> None:
        if self._detector is None:
            self._detector = VoiceDetector(self.use_silero)
            log.info("voice detection: %s", self._detector.kind)

    def stop(self) -> None:
        self._stop.set()

    def record(self) -> tuple[np.ndarray, bool]:
        """Record until you stop talking. Returns (audio float32 trimmed to the speech, heard_speech)."""
        import sounddevice as sd

        self.load()
        det = self._detector
        det.reset()
        ep = Endpointer(self.silence_seconds, self.max_seconds)
        frames: list[np.ndarray] = []
        self._stop.clear()
        self.recording = True
        try:
            with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=FRAME) as stream:
                while not self._stop.is_set():
                    data, _ = stream.read(FRAME)
                    x = data[:, 0].copy()
                    frames.append(x)
                    if ep.push(det.is_speech(x)):
                        break
        finally:
            self.recording = False
        audio = np.concatenate(frames) if frames else np.zeros(0, dtype=np.float32)
        if ep.started:
            log.info("recorded %.1fs, speech %.1fs-%.1fs (%s)", ep.n * FRAME_SECONDS,
                     ep.first_speech * FRAME_SECONDS, (ep.last_speech + 1) * FRAME_SECONDS, det.kind)
        return ep.trim(audio), ep.started


# --- speech to text --------------------------------------------------------------------------
_HALLUCINATIONS = {"thank you", "thanks for watching", "you", "bye", ""}
_REPEAT = re.compile(r"^\s*(.+?)[\s.,!?]+\1[\s.,!?]*$", re.IGNORECASE)


def clean_transcript(text: str) -> str:
    """Drop Whisper's classic near-silence hallucinations and collapse 'X. X.' repeats."""
    text = text.strip()
    m = _REPEAT.match(text)
    if m:
        text = m.group(1).strip()
    if text.lower().strip(" .!?") in _HALLUCINATIONS:
        return ""
    return text


class SpeechToText:
    """Whisper via onnx-asr + ONNX Runtime.

    (faster-whisper is not used: its CTranslate2 DLL is unsigned, and Windows Smart App Control
    blocks it. ONNX Runtime is signed by Microsoft, so it runs everywhere.)
    """

    def __init__(self, cfg: dict):
        stt = cfg.get("stt", {})
        self.model_name = stt.get("model", "whisper-base")
        self.quantization = stt.get("quantization") or None
        self.language = stt.get("language", "en")
        self._model = None
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._model is None:
                _quiet_hf()
                import onnx_asr
                import onnxruntime

                onnxruntime.set_default_logger_severity(3)  # hide harmless graph warnings
                t = time.perf_counter()
                # downloads the model the first time (whisper-base ~150 MB, whisper-small.en int8 ~250 MB)
                self._model = onnx_asr.load_model(self.model_name, quantization=self.quantization)
                log.info("speech model %s (%s) loaded in %.1fs", self.model_name,
                         self.quantization or "default", time.perf_counter() - t)

    def transcribe(self, audio: np.ndarray) -> str:
        if audio.size < SAMPLE_RATE * 0.3:
            return ""
        self.load()
        t = time.perf_counter()
        name = self.model_name.lower()
        # English-only models (".en") have no language token
        use_lang = self.language and "whisper" in name and not name.endswith(".en")
        kwargs = {"language": self.language} if use_lang else {}
        try:
            text = self._model.recognize(audio.astype(np.float32), sample_rate=SAMPLE_RATE, **kwargs)
        except TypeError:  # model doesn't take a language option
            text = self._model.recognize(audio.astype(np.float32), sample_rate=SAMPLE_RATE)
        text = (text if isinstance(text, str) else getattr(text, "text", str(text))).strip()
        log.info("transcribed %.1fs of audio in %.1fs: %r", audio.size / SAMPLE_RATE, time.perf_counter() - t, text)
        return clean_transcript(text)
