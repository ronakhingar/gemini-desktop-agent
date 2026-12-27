# Gemini Desktop Agent

A lightweight Python agent using the **Gemini Interactions API** (`computer_use`) to control your macOS desktop, **background (non-foreground) application windows**, and **background Chrome/Chromium tabs** via Playwright CDP.

## What You Need

1. **A Gemini API Key** (free or paid tier) from [Google AI Studio](https://aistudio.google.com/).
2. **The local `.venv` Python environment** (managed via `uv`).
3. **macOS Permissions for your Terminal app** (Terminal, iTerm2, Warp, etc.):
   - **System Settings → Privacy & Security → Screen Recording**: enable your terminal app so `mss` and `screencapture` can capture the screen or background windows.
   - **System Settings → Privacy & Security → Accessibility**: enable your terminal app so `pyautogui` and Quartz `CGEventPostToPid` can send mouse/keyboard events.

> **Safety Fail-Safe:** `pyautogui.FAILSAFE = True` is enabled in foreground desktop mode. Move your mouse cursor to the **top-left corner** of the screen at any time to immediately abort the agent.

## Running the Agent

1. Export your API key (or put `GEMINI_API_KEY=...` in a local `.env` file, which is auto-loaded):

```bash
export GEMINI_API_KEY="your-api-key-here"
```

2. Run from this project directory using `.venv/bin/python`:

### Mode 1: Foreground Desktop (Default)

```bash
cd /Users/ronakhingar/gemini-desktop-agent
.venv/bin/python agent.py "Open Calculator and compute 42 * 17."
```

### Mode 2: Background App Window (`--app`)

Target a specific application window—even when it is occluded or in the background—using in-process Quartz `CGWindowListCreateImage` (with `screencapture -l <window_id>` fallback, downscaled to JPEG for fast turns) and `Quartz.CGEventPostToPid`:

First, list all open windows to find the exact app name or window title:

```bash
.venv/bin/python agent.py --list-windows
```

Output format: `owner | title | window_id | pid | (x, y, widthxheight)`

Then target the window without stealing focus:

```bash
.venv/bin/python agent.py --app "Google Chrome" --window-title "Docs" "Scroll down and summarize the section."
```

> **Games & CrossOver Caveat (`--focus-on-act`):** Some games and Wine/CrossOver windows (e.g., Stronghold 3) ignore `CGEventPostToPid` events. Pass `--focus-on-act` to combine **cropped window vision** (no Dock/Stage Manager distractions) with **foreground hardware input** (`pyautogui`) and a live **cursor overlay** (disable with `--no-cursor-overlay`), and run games in windowed mode (`fullscreen="false"`) for best accuracy.

```bash
.venv/bin/python agent.py --app "CrossOver" --focus-on-act "Open the skirmish menu and start a new match."
```

### Mode 3: Background Browser Tab (`--cdp-url`)

Control a background Chrome/Chromium tab via Playwright CDP (`environment="browser"`) without stealing your foreground cursor or keyboard focus.

Launch Chrome with remote debugging enabled:

```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --remote-debugging-port=9222
```

Then attach the agent to a specific tab by index or title:

```bash
.venv/bin/python agent.py \
  --cdp-url http://localhost:9222 \
  --tab-title "GitHub" \
  "Find the latest open issue and summarize it."
```

You can also use `--tab-index 1` (default: `0`) instead of `--tab-title`.

### All CLI Flags

- `--list-windows`: Print all open normal-layer windows (`owner | title | window_id | pid | bounds`) and exit `0`.
- `--app`: Target a specific app window (even in the background) by owner name.
- `--window-title`: Optional substring filter when `--app` has multiple windows.
- `--focus-on-act`: Activate the target app and route input through foreground hardware `pyautogui` while keeping cropped window vision (for games/CrossOver that ignore background events).
- `--no-cursor-overlay`: Disable drawing the red/white cursor position overlay on captured screenshots.
- `--cdp-url`: Connect to an existing Chrome/Chromium via Playwright CDP (e.g. `http://localhost:9222`).
- `--tab-index`: Browser tab index when using `--cdp-url` (default: `0`).
- `--tab-title`: Optional tab title substring when using `--cdp-url`.
- `--model`: Gemini model ID (default: `gemini-4-hydrogen`; e.g. `gemini-3.5-flash-lite` or `gemini-helium`).
- `--max-turns`: Maximum Observe-Think-Act turns (default: `15`).
- `--delay`: Seconds to wait after executing actions before taking the next screenshot (default: `0.5`).

## Running Tests

```bash
cd /Users/ronakhingar/gemini-desktop-agent
.venv/bin/python -m pytest -v
```
