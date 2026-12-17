"""Optional 'Hey Jarvis' wake word with openWakeWord (free, offline)."""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)


def _skip_custom_verifier() -> None:
    """openwakeword imports scikit-learn only for its optional 'custom verifier' training feature.
    scikit-learn's compiled modules are unsigned and blocked by Smart App Control on some PCs, so we
    register a placeholder for that one sub-module and never load scikit-learn at all."""
    import sys
    import types

    name = "openwakeword.custom_verifier_model"
    if name not in sys.modules:
        stub = types.ModuleType(name)

        def train_custom_verifier(*_args, **_kwargs):
            raise RuntimeError("Custom verifier training is not available in Jarvis.")

        stub.train_custom_verifier = train_custom_verifier
        sys.modules[name] = stub


class WakeWordListener(threading.Thread):
    def __init__(self, cfg: dict, on_wake: Callable[[], None]):
        super().__init__(name="wake-word", daemon=True)
        ww = cfg.get("wake_word", {})
        self.model_name = ww.get("model", "hey_jarvis")
        self.threshold = float(ww.get("threshold", 0.5))
        self.on_wake = on_wake
        self.paused = threading.Event()
        self.ready = threading.Event()
        self.error: str | None = None

    def run(self) -> None:
        try:
            _skip_custom_verifier()
            import openwakeword
            import openwakeword.utils
            import sounddevice as sd
            from openwakeword.model import Model

            try:
                openwakeword.utils.download_models(model_names=[self.model_name])
            except Exception:
                log.warning("could not download wake word models", exc_info=True)
            model = Model(wakeword_models=[self.model_name], inference_framework="onnx")
        except Exception as exc:
            self.error = f"Wake word unavailable: {exc}"
            log.exception("wake word init failed")
            self.ready.set()
            return
        self.ready.set()
        chunk = 1280  # 80 ms at 16 kHz
        with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=chunk) as stream:
            while True:
                data, _ = stream.read(chunk)
                if self.paused.is_set():
                    continue  # keep draining the mic while Jarvis is listening/speaking
                scores = model.predict(np.asarray(data[:, 0]))
                if any(score >= self.threshold for score in scores.values()):
                    log.info("wake word detected: %s", scores)
                    model.reset()
                    self.paused.set()
                    threading.Thread(target=self._fire, daemon=True).start()

    def _fire(self) -> None:
        try:
            self.on_wake()
        finally:
            time.sleep(0.5)
            self.paused.clear()
