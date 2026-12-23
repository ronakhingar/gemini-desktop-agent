"""Gemini Computer Use macOS desktop agent using the Interactions API."""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
import time
from collections.abc import Callable
from typing import Any

import mss
import pyautogui
from google import genai
from PIL import Image

DEFAULT_MODEL = "gemini-helium"
DEFAULT_MAX_TURNS = 15
DEFAULT_DELAY = 0.5
NORMALIZED_MAX = 999
NORMALIZED_SCALE = 1000

pyautogui.FAILSAFE = True

KEY_MAP: dict[str, str] = {
    "control": "ctrl",
    "ctrl": "ctrl",
    "meta": "command",
    "super": "command",
    "command": "command",
    "cmd": "command",
    "alt": "option",
    "option": "option",
    "shift": "shift",
    "return": "enter",
    "enter": "enter",
    "escape": "esc",
    "esc": "esc",
    "backspace": "backspace",
    "delete": "delete",
    "tab": "tab",
    "space": "space",
    "arrowup": "up",
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "pageup": "pageup",
    "pagedown": "pagedown",
    "home": "home",
    "end": "end",
}


def map_key(key: str) -> str:
    """Normalize Gemini key names to PyAutoGUI key identifiers for macOS."""
    cleaned = key.strip()
    return KEY_MAP.get(cleaned.lower(), cleaned.lower())


def denormalize_x(x: int | float, screen_width: int) -> int:
    """Convert a normalized 0-999 X coordinate to logical screen points."""
    if screen_width <= 0:
        raise ValueError(f"screen_width must be positive, got {screen_width}")
    px = int(x / NORMALIZED_SCALE * screen_width)
    return max(0, min(screen_width - 1, px))


def denormalize_y(y: int | float, screen_height: int) -> int:
    """Convert a normalized 0-999 Y coordinate to logical screen points."""
    if screen_height <= 0:
        raise ValueError(f"screen_height must be positive, got {screen_height}")
    py = int(y / NORMALIZED_SCALE * screen_height)
    return max(0, min(screen_height - 1, py))


def _denormalize_point(
    args: dict[str, Any],
    width: int,
    height: int,
    x_key: str = "x",
    y_key: str = "y",
) -> tuple[int, int]:
    """Extract and denormalize an (x, y) coordinate pair from action args."""
    return (
        denormalize_x(args[x_key], width),
        denormalize_y(args[y_key], height),
    )


def capture_screenshot_b64() -> str:
    """Capture the primary desktop monitor via mss and return base64-encoded PNG."""
    with mss.mss() as sct:
        monitor = sct.monitors[1]
        raw = sct.grab(monitor)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def _pointer_action(
    fn: Callable[..., Any],
    args: dict[str, Any],
    width: int,
    height: int,
    **extra_kwargs: Any,
) -> dict[str, Any]:
    px, py = _denormalize_point(args, width, height)
    fn(x=px, y=py, **extra_kwargs)
    return {"status": "success", "x": px, "y": py}


def _handle_click(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    return _pointer_action(pyautogui.click, args, width, height)


def _handle_double_click(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    return _pointer_action(pyautogui.doubleClick, args, width, height)


def _handle_triple_click(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    return _pointer_action(pyautogui.tripleClick, args, width, height)


def _handle_middle_click(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    return _pointer_action(pyautogui.middleClick, args, width, height)


def _handle_right_click(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    return _pointer_action(pyautogui.rightClick, args, width, height)


def _handle_mouse_down(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    button = args.get("button", "left")
    if "x" in args and "y" in args:
        return _pointer_action(pyautogui.mouseDown, args, width, height, button=button)
    pyautogui.mouseDown(button=button)
    return {"status": "success", "button": button}


def _handle_mouse_up(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    button = args.get("button", "left")
    if "x" in args and "y" in args:
        return _pointer_action(pyautogui.mouseUp, args, width, height, button=button)
    pyautogui.mouseUp(button=button)
    return {"status": "success", "button": button}


def _handle_move(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    px, py = _denormalize_point(args, width, height)
    pyautogui.moveTo(px, py)
    return {"status": "success", "x": px, "y": py}


def _handle_type(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    del width, height
    text = str(args.get("text", ""))
    pyautogui.write(text, interval=0.02)
    if args.get("press_enter"):
        pyautogui.press("enter")
    return {"status": "success", "typed_length": len(text)}


def _handle_drag_and_drop(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    start_x_key = "start_x" if "start_x" in args else "x"
    start_y_key = "start_y" if "start_y" in args else "y"
    end_x_key = "end_x" if "end_x" in args else "destination_x"
    end_y_key = "end_y" if "end_y" in args else "destination_y"

    sx, sy = _denormalize_point(args, width, height, start_x_key, start_y_key)
    ex, ey = _denormalize_point(args, width, height, end_x_key, end_y_key)
    pyautogui.moveTo(sx, sy)
    pyautogui.dragTo(ex, ey, duration=0.4, button="left")
    return {"status": "success", "start": [sx, sy], "end": [ex, ey]}


def _handle_wait(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    del width, height
    seconds = float(args.get("seconds", args.get("duration", 1)))
    time.sleep(max(0.0, seconds))
    return {"status": "success", "waited_seconds": seconds}


def _handle_press_key(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    del width, height
    key = map_key(str(args["key"]))
    pyautogui.press(key)
    return {"status": "success", "key": key}


def _handle_key_down(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    del width, height
    key = map_key(str(args["key"]))
    pyautogui.keyDown(key)
    return {"status": "success", "key": key}


def _handle_key_up(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    del width, height
    key = map_key(str(args["key"]))
    pyautogui.keyUp(key)
    return {"status": "success", "key": key}


def _handle_hotkey(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    del width, height
    keys = [map_key(str(k)) for k in args.get("keys", [])]
    if keys:
        pyautogui.hotkey(*keys)
    return {"status": "success", "keys": keys}


def _handle_take_screenshot(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    del args, width, height
    return {"status": "success"}


def _handle_scroll(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    if "x" in args and "y" in args:
        px, py = _denormalize_point(args, width, height)
        pyautogui.moveTo(px, py)

    direction = str(args.get("direction", "down")).lower()
    magnitude = int(args.get("magnitude_in_pixels", args.get("magnitude", 300)))
    clicks = max(1, round(abs(magnitude) / 50))

    if direction == "up":
        pyautogui.scroll(clicks)
    elif direction == "down":
        pyautogui.scroll(-clicks)
    elif direction == "left":
        pyautogui.hscroll(-clicks)
    elif direction == "right":
        pyautogui.hscroll(clicks)
    else:
        return {"status": "error", "error": f"Unknown scroll direction: {direction}"}

    return {"status": "success", "direction": direction, "clicks": clicks}


ACTION_HANDLERS: dict[str, Callable[[dict[str, Any], int, int], dict[str, Any]]] = {
    "click": _handle_click,
    "double_click": _handle_double_click,
    "triple_click": _handle_triple_click,
    "middle_click": _handle_middle_click,
    "right_click": _handle_right_click,
    "mouse_down": _handle_mouse_down,
    "mouse_up": _handle_mouse_up,
    "move": _handle_move,
    "type": _handle_type,
    "drag_and_drop": _handle_drag_and_drop,
    "wait": _handle_wait,
    "press_key": _handle_press_key,
    "key_down": _handle_key_down,
    "key_up": _handle_key_up,
    "hotkey": _handle_hotkey,
    "take_screenshot": _handle_take_screenshot,
    "scroll": _handle_scroll,
}


def execute_desktop_action(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Dispatch a single ENVIRONMENT_DESKTOP action to PyAutoGUI."""
    handler = ACTION_HANDLERS.get(name)
    if handler is None:
        return {"status": "error", "error": f"Unsupported action: {name}"}

    screen_width, screen_height = pyautogui.size()
    return handler(args or {}, screen_width, screen_height)


def build_function_responses(
    call_results: list[tuple[str, str, dict[str, Any]]],
    screenshot_b64: str,
) -> list[dict[str, Any]]:
    """Build Interactions API function_result payloads with text status and PNG screenshot."""
    responses: list[dict[str, Any]] = []
    for call_id, name, result in call_results:
        responses.append(
            {
                "type": "function_result",
                "call_id": call_id,
                "name": name,
                "result": [
                    {"type": "text", "text": json.dumps(result)},
                    {
                        "type": "image",
                        "data": screenshot_b64,
                        "mime_type": "image/png",
                    },
                ],
            }
        )
    return responses


def _extract_function_calls(interaction: Any) -> list[Any]:
    steps = getattr(interaction, "steps", None) or []
    return [step for step in steps if getattr(step, "type", None) == "function_call"]


def run_agent(
    prompt: str,
    model: str = DEFAULT_MODEL,
    max_turns: int = DEFAULT_MAX_TURNS,
    delay: float = DEFAULT_DELAY,
) -> int:
    """Run the Observe-Think-Act desktop loop using Gemini Interactions API."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print(
            "Error: GEMINI_API_KEY environment variable is not set.\n"
            "Get a free or paid key from Google AI Studio (https://aistudio.google.com/)\n"
            "and export it in your shell before running:\n"
            "  export GEMINI_API_KEY='your-api-key-here'",
            file=sys.stderr,
        )
        return 1

    client = genai.Client(api_key=api_key)
    tools = [{"type": "computer_use", "environment": "desktop"}]

    initial_screenshot = capture_screenshot_b64()
    next_input: Any = [
        {"type": "text", "text": prompt},
        {"type": "image", "data": initial_screenshot, "mime_type": "image/png"},
    ]
    previous_interaction_id: str | None = None

    for turn in range(1, max_turns + 1):
        print(f"\n[Turn {turn}/{max_turns}] Querying {model}...")
        create_kwargs: dict[str, Any] = {
            "model": model,
            "input": next_input,
            "tools": tools,
        }
        if previous_interaction_id is not None:
            create_kwargs["previous_interaction_id"] = previous_interaction_id

        interaction = client.interactions.create(**create_kwargs)
        previous_interaction_id = interaction.id

        output_text = getattr(interaction, "output_text", None)
        if output_text:
            print(f"[Model] {output_text}")

        function_calls = _extract_function_calls(interaction)
        if not function_calls:
            print("[Done] No further actions requested.")
            return 0

        call_results: list[tuple[str, str, dict[str, Any]]] = []
        for call in function_calls:
            name = call.name
            args = dict(call.arguments or {})
            print(f"  -> Action: {name}({args})")
            try:
                result = execute_desktop_action(name, args)
            except pyautogui.FailSafeException:
                print(
                    "\n[Aborted] PyAutoGUI fail-safe triggered (mouse moved to top-left corner).",
                    file=sys.stderr,
                )
                return 130
            except Exception as exc:  # noqa: BLE001
                result = {"status": "error", "error": str(exc)}
            call_results.append((call.id, name, result))

        if delay > 0:
            time.sleep(delay)

        screenshot_b64 = capture_screenshot_b64()
        next_input = build_function_responses(call_results, screenshot_b64)

    print(f"\n[Stopped] Reached max turns ({max_turns}).")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Gemini Computer Use macOS desktop agent",
    )
    parser.add_argument(
        "prompt",
        help="Task instruction for the desktop agent",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Gemini model ID (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=DEFAULT_MAX_TURNS,
        help=f"Maximum interaction turns (default: {DEFAULT_MAX_TURNS})",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help=f"Seconds to wait after executing actions before screenshot (default: {DEFAULT_DELAY})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    return run_agent(
        prompt=args.prompt,
        model=args.model,
        max_turns=args.max_turns,
        delay=args.delay,
    )


if __name__ == "__main__":
    raise SystemExit(main())
