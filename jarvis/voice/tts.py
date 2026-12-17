"""Text-to-speech with the voice built into Windows (SAPI) - free and offline."""
from __future__ import annotations

import logging
import queue
import threading

log = logging.getLogger(__name__)

_ASYNC, _PURGE = 1, 2
_STOP = object()


class TTS:
    def __init__(self, cfg: dict):
        tts = cfg.get("tts", {})
        self.enabled = tts.get("enabled", True)
        self.rate = int(tts.get("rate", 1))
        self.voice_name = (tts.get("voice") or "").lower()
        self._q: queue.Queue = queue.Queue()
        if self.enabled:
            threading.Thread(target=self._run, name="tts", daemon=True).start()

    def _run(self) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        voice.Rate = max(-10, min(10, self.rate))
        if self.voice_name:
            for v in voice.GetVoices():
                if self.voice_name in v.GetDescription().lower():
                    voice.Voice = v
                    break
        while True:
            item = self._q.get()
            try:
                if item is _STOP:
                    voice.Speak("", _ASYNC | _PURGE)
                elif item:
                    voice.Speak(item, _ASYNC)
            except Exception:
                log.exception("speech failed")

    def say(self, text: str) -> None:
        if self.enabled and text:
            self._q.put(text)

    def stop(self) -> None:
        if self.enabled:
            self._q.put(_STOP)

    @staticmethod
    def list_voices() -> list[str]:
        import win32com.client

        return [v.GetDescription() for v in win32com.client.Dispatch("SAPI.SpVoice").GetVoices()]
