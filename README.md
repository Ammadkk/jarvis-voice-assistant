# Jarvis: a free voice assistant for Windows

Talk to your PC and it does the work: open apps, click buttons, type, control volume, set timers,
find files, manage windows. Everything runs **on your computer, for free, with no API key**. A free
Gemini key is optional; add one only if you want Jarvis to *look at* your screen.

## Start it

| How | What you get |
|---|---|
| Double-click `run_jarvis.bat` | The overlay window, hotkeys and voice (the normal way) |
| `.venv\Scripts\python -m jarvis --no-voice` | The overlay with a text box only |
| `.venv\Scripts\python -m jarvis --text` | Type commands in the terminal (good for testing) |
| `.venv\Scripts\python -m jarvis --once "volume 30"` | Run one command and exit |
| `.venv\Scripts\python -m jarvis --list-tools` | Everything Jarvis can do |

A small window appears in the bottom-right corner of the screen.

- **Ctrl+Alt+J**: speak. Jarvis stops listening when you pause; press again to stop early.
- **Ctrl+Alt+K**: type a command instead.
- **Esc**: stop whatever Jarvis is doing, including talking.
- For "Hey Jarvis" hands-free, set `wake_word: enabled: true` in `config.yaml`.

Ollama must be running for the AI features. It usually starts with Windows.

## Things you can say

Most of these run instantly with no AI:

- **Apps:** "open Spotify", "close Chrome", "switch to Slack", "what's open"
- **Typing:** "open Notepad and type hello world", "press control S", "select all", "save", "undo"
- **Clicking:** "click Send", "click the File menu", "press the Download button"
- **Windows:** "snap left", "maximize", "minimize", "move this window to the other monitor", "show desktop"
- **System:** "volume 30", "turn it up", "mute", "brightness 70", "battery", "system status", "take a screenshot", "lock the computer"
- **Media:** "pause", "next song", "play lofi on YouTube"
- **Web:** "search for flights to Dubai", "open GitHub", "open youtube.com"
- **Timers:** "timer for 10 minutes", "remind me to call mom in 20 minutes", "remind me to stretch at 5pm"
- **Files:** "find my resume pdf" then "open the second one", "open downloads", "tidy up my downloads" (undo with "undo tidy")
- **Routines:** "work mode", "focus mode", "good night". Edit them in `routines.yaml`.

Anything else goes to the local AI, for example "it's too loud, turn it down a bit and open my
Downloads folder", "write a short thank-you note and type it", or "what's the capital of Japan".

## How it decides (and what it costs)

```
your words ──► rules (instant, ~0.1 s) ──► local AI: Ollama qwen2.5:3b (free, offline, ~3-15 s)
                                              └─ fails twice, or "look at my screen" ──► Gemini free tier (optional)
```

- **Clicking works without a vision AI.** Jarvis reads the names of buttons and menus from Windows
  UI Automation, the accessibility tree that screen readers use. If a button has no name, Jarvis
  reads the words on screen with Windows' built-in OCR and clicks them.
- **Local AI:** `qwen2.5:3b` through Ollama. In our tests it chose tools far better than
  `llama3.2:3b`, which is kept as the fallback. Change `brain.local.model` in `config.yaml` to switch.
- **Gemini (optional):** get a free key at <https://aistudio.google.com/apikey>, copy `.env.example`
  to `.env` and paste the key.
  - Jarvis counts its own requests (`daily_limit`) so it doesn't burn your free quota.
  - When Google says the quota is used up, Jarvis falls back to OCR plus the local AI.
  - Set `allow_screenshots: false` to never send your screen to Google. Check Google's free-tier
    terms: free-tier data may be used to improve their products.
- **Without Gemini,** "what's on my screen?" still works: Windows OCR reads the text and the local AI
  answers.

## Safety

- Shutdown, restart, sleep and tidying Downloads always ask first (`safety.confirm_dangerous`).
- Shutdown and restart wait 30 seconds; say "cancel shutdown" to stop them.
- **Esc** stops a task. Moving the mouse while Jarvis is clicking also stops it (`abort_on_mouse_move`).
- Closing apps is polite (like clicking X), so apps can still ask to save.

## Known limits on this PC

- **No graphics card:** the local AI takes about 3–15 seconds per request.
  - The first request after loading takes about 1.5 minutes. Jarvis pre-loads the model at startup
    and keeps it in memory for 2 hours (`keep_alive`).
- **Small AI models make mistakes,** especially with arithmetic (it once said 3 hours = 90 minutes).
  Use it for actions, not maths.
- **Smart App Control blocks some unsigned libraries here,** so a few standard packages are avoided:
  - Speech recognition uses Whisper on ONNX Runtime (`onnx-asr`) instead of `faster-whisper`, whose
    CTranslate2 DLL is blocked.
  - The wake word skips openWakeWord's optional scikit-learn feature, which is blocked too.
- **Clicking by name fails on apps that don't expose accessibility info,** such as some games and
  canvas apps. OCR, or Gemini if you add a key, covers part of that.
- Timers only run while Jarvis is running.

## Files

```
jarvis/
  main.py           overlay app, hotkeys, console mode
  assistant.py      rules -> local AI -> Gemini
  router.py         instant rule-based commands
  tools.py          the tool registry shared by rules and both AIs
  skills/           apps, windows, system, files, timers, typing, web, routines
  screen/           UI Automation clicking, Windows OCR, screen capture
  brain/            ollama_brain.py (local), gemini_brain.py (free tier)
  voice/            speech-to-text, Windows text-to-speech, wake word
  ui/overlay.py     the little window
config.yaml         settings      routines.yaml   your routines
logs/jarvis.log     what Jarvis heard, did, and how long it took
```

Run the tests with `.venv\Scripts\python -m pytest -q`.

## Adding a new ability

Add a function with `@tool(...)` in any file under `jarvis/skills/`. Both AIs see it automatically.
To make it instant, also add a pattern in `router.py`.
