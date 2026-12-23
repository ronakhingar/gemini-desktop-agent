# Stronghold 3 — Gemini Computer Use macOS Desktop Agent

A lightweight Python desktop agent that uses the **Gemini Interactions API** (`computer_use` with `environment="desktop"`) to observe your macOS screen via `mss` and control mouse/keyboard actions via `pyautogui`.

## What You Need

No large desktop app or browser bundle download is required:

1. **A Gemini API Key** (free or paid tier) from [Google AI Studio](https://aistudio.google.com/).
2. **The local `.venv` Python environment** (already configured in this folder).
3. **macOS Permissions for your Terminal app** (Terminal, iTerm2, Warp, etc.):
   - **System Settings → Privacy & Security → Screen Recording**: enable your terminal app so `mss` can capture the screen.
   - **System Settings → Privacy & Security → Accessibility**: enable your terminal app so `pyautogui` can move/click the mouse and send keystrokes.

> **Safety Fail-Safe:** `pyautogui.FAILSAFE = True` is enabled. Move your mouse cursor to the **top-left corner** of the screen at any time to immediately abort the agent.

## Tip: Run Stronghold 3 in Windowed Mode

For best results with desktop screenshots and click accuracy on macOS Retina displays, run Stronghold 3 in windowed mode by setting:

```xml
fullscreen="false"
```

in your Stronghold 3 graphics config file before launching the game.

## Running the Agent

1. Export your API key:

```bash
export GEMINI_API_KEY="your-api-key-here"
```

2. Run the agent from this project directory using `.venv/bin/python`:

```bash
cd /Users/ronakhingar/stronghold3-computer-use
.venv/bin/python agent.py "In Stronghold 3, open the skirmish menu and start a new match."
```

### Optional Flags

- `--model`: Gemini model ID (default: `gemini-helium`; e.g. `gemini-4-hydrogen`, `gemini-3.8-flash`)
- `--max-turns`: Maximum Observe-Think-Act turns (default: `15`)
- `--delay`: Seconds to wait after executing actions before taking the next screenshot (default: `0.5`)

Example with custom options:

```bash
.venv/bin/python agent.py \
  --model gemini-3.8-flash \
  --max-turns 20 \
  --delay 0.75 \
  "Place a stockpile near the keep in Stronghold 3."
```

## Running Tests

```bash
cd /Users/ronakhingar/stronghold3-computer-use
.venv/bin/pytest -v
```
