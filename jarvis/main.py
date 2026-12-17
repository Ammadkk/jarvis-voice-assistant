"""Entry point.

    python -m jarvis               overlay + hotkeys + voice (the normal way)
    python -m jarvis --no-voice    overlay + text box only
    python -m jarvis --text        console mode (type commands in the terminal)
    python -m jarvis --once "open notepad"
"""
from __future__ import annotations

import argparse
import logging
import os
import queue
import sys
import threading
import winsound

from .config import load_config, setup_logging
from .core import ctx, ensure_com, set_dpi_awareness

log = logging.getLogger("jarvis")


def _brain_summary(assistant) -> str:
    local = assistant.local
    if local and local.ready():
        local_s = f"local: {local.model} ✓"
    elif local:
        local_s = "local: Ollama not reachable ✗"
    else:
        local_s = "local: off"
    if assistant.gemini and assistant.gemini.ready():
        used = assistant.gemini.usage.used_today()
        gem_s = f"Gemini: {assistant.gemini.model} ✓ ({used}/{assistant.gemini.usage.limit} today)"
    else:
        gem_s = "Gemini: off (no key)"
    return f"rules ✓ · {local_s} · {gem_s}"


# --- console mode ----------------------------------------------------------------------------
def run_console(assistant) -> None:
    print(f"Jarvis console. Brains: {_brain_summary(assistant)}")
    print("Type a command (e.g. 'volume 30', 'open notepad'), or 'quit'.\n")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in ("quit", "exit", "bye"):
            break
        if text:
            print(f"Jarvis: {assistant.handle(text)}")


# --- GUI mode --------------------------------------------------------------------------------
class App:
    def __init__(self, assistant, cfg: dict, voice: bool):
        import keyboard

        from .ui.overlay import Overlay
        from .voice.tts import TTS

        self.assistant = assistant
        self.cfg = cfg
        self.commands: queue.Queue[str] = queue.Queue()
        self.busy = threading.Event()
        self._listen_lock = threading.Lock()
        hk = cfg["hotkeys"]
        hint = (f"Press {hk['listen']} and speak, or {hk['type']} to type. {hk['abort']} stops me.\n"
                f"{_brain_summary(assistant)}")
        self.overlay = Overlay(cfg.get("assistant_name", "Jarvis"), hint, self.submit, self.quit)
        self.tts = TTS(cfg)

        ctx.speak = self.say
        ctx.notify = self.say
        ctx.status = lambda state: self.overlay.set_status(state)
        ctx.confirm = self._confirm

        threading.Thread(target=self._worker, name="worker", daemon=True).start()

        self.recorder = self.stt = None
        if voice:
            from .voice.stt import Recorder, SpeechToText

            self.recorder = Recorder(cfg)
            self.stt = SpeechToText(cfg)
            threading.Thread(target=self._preload_stt, daemon=True).start()
            keyboard.add_hotkey(hk["listen"], self.listen)
            if cfg["wake_word"].get("enabled"):
                from .voice.wake import WakeWordListener

                self.wake = WakeWordListener(cfg, self._listen_once)
                self.wake.start()
        keyboard.add_hotkey(hk["type"], self.overlay.focus_input)
        keyboard.add_hotkey(hk["abort"], self.abort)

        if assistant.local and assistant.local.ready():
            threading.Thread(target=assistant.local.warm_up, name="warm-up", daemon=True).start()

    def _preload_stt(self) -> None:
        try:
            self.overlay.set_status("idle", "loading speech model…")
            self.recorder.load()
            self.stt.load()
            self.overlay.set_status("idle")
        except Exception as exc:
            log.exception("speech model failed to load")
            self.overlay.set_status("error", "speech model failed")
            self.overlay.show(f"Speech recognition unavailable: {exc}. You can still type.")

    # --- callbacks ----------------------------------------------------------------------------
    def say(self, text: str) -> None:
        self.overlay.show(text)
        self.tts.say(text)

    def _confirm(self, question: str) -> bool:
        self.tts.say(question)
        return self.overlay.ask(question)

    def submit(self, text: str) -> None:
        self.overlay.show(f"You: {text}", muted=True)
        self.commands.put(text)

    def _worker(self) -> None:
        ensure_com()
        while True:
            text = self.commands.get()
            self.busy.set()
            self.overlay.set_status("thinking")
            try:
                reply = self.assistant.handle(text)
            except Exception as exc:
                log.exception("command failed")
                reply = f"Something went wrong: {exc}"
            finally:
                self.busy.clear()
            self.overlay.set_status("idle")
            if reply:
                self.say(reply)

    def listen(self) -> None:
        """Hotkey: start listening, or stop early if already listening."""
        if self.recorder and self.recorder.recording:
            self.recorder.stop()
            return
        if not self._listen_lock.locked():
            threading.Thread(target=self._listen_once, name="listen", daemon=True).start()

    def _listen_once(self) -> None:
        if not self._listen_lock.acquire(blocking=False):
            return
        try:
            self.tts.stop()
            winsound.Beep(880, 70)
            self.overlay.set_status("listening")
            self.overlay.show("Listening…", muted=True)
            try:
                audio, heard = self.recorder.record()
            except Exception as exc:
                log.exception("microphone error")
                self.overlay.set_status("error")
                self.say(f"I can't use the microphone: {exc}")
                return
            if not heard:
                self.overlay.set_status("idle")
                self.overlay.show("I didn't hear anything.", muted=True)
                return
            self.overlay.set_status("transcribing")
            text = self.stt.transcribe(audio)
            if not text:
                self.overlay.set_status("idle")
                self.overlay.show("Sorry, I didn't catch that.", muted=True)
                return
            self.submit(text)
        finally:
            self._listen_lock.release()

    def abort(self) -> None:
        self.tts.stop()
        if self.recorder and self.recorder.recording:
            self.recorder.stop()
        if self.busy.is_set():
            ctx.abort_event.set()
            self.overlay.show("Stopping…")

    def quit(self) -> None:
        import keyboard

        keyboard.unhook_all()
        self.overlay.close()
        os._exit(0)  # mic/wake threads are daemons blocked in C; exit hard

    def run(self) -> None:
        self.overlay.mainloop()


def main() -> None:
    ap = argparse.ArgumentParser(prog="jarvis", description="Free, local-first voice assistant for Windows.")
    ap.add_argument("--text", action="store_true", help="console mode: type commands in the terminal")
    ap.add_argument("--once", metavar="COMMAND", help="run one command and exit")
    ap.add_argument("--no-voice", action="store_true", help="overlay with text box only, no microphone")
    ap.add_argument("--config", help="path to config.yaml")
    ap.add_argument("--list-tools", action="store_true", help="print every tool Jarvis can use")
    ap.add_argument("--list-voices", action="store_true", help="print the Windows voices you can use in config.yaml")
    ap.add_argument("--debug", action="store_true", help="verbose log in logs/jarvis.log")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):  # icons in window/button names would crash a cp1252 console
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if args.list_voices:
        from .voice.tts import TTS

        print("\n".join(TTS.list_voices()))
        return

    set_dpi_awareness()
    cfg = load_config(args.config)
    setup_logging(logging.DEBUG if args.debug else logging.INFO)
    ctx.config = cfg

    from .assistant import Assistant
    from .tools import REGISTRY

    assistant = Assistant(cfg)
    if args.list_tools:
        for t in REGISTRY.values():
            flags = " [asks first]" if t.dangerous else ""
            print(f"{t.name:22} {t.description}{flags}")
        return
    if args.once:
        print(assistant.handle(args.once))
        return
    if args.text:
        run_console(assistant)
        return
    App(assistant, cfg, voice=not args.no_voice).run()


if __name__ == "__main__":
    main()
