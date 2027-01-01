"""Gemini Computer Use macOS desktop, background-window, and CDP browser agent."""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import mss
import pyautogui
from google import genai
from PIL import Image

import window_manager

DEFAULT_MODEL = "gemini-4-hydrogen"
DEFAULT_MAX_TURNS = 15
DEFAULT_DELAY = 0.5
NORMALIZED_MAX = 999
NORMALIZED_SCALE = 1000

encode_pil_image = window_manager.encode_pil_image
draw_cursor_overlay = window_manager.draw_cursor_overlay


def _load_dotenv(dotenv_path: str | os.PathLike[str] | None = None) -> None:
    """Load key=value pairs from .env into os.environ if GEMINI_API_KEY is not set."""
    if os.environ.get("GEMINI_API_KEY"):
        return
    path = Path(dotenv_path) if dotenv_path is not None else Path(__file__).resolve().parent / ".env"
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        value = value.strip().strip('"').strip("'")
        if key and not os.environ.get(key):
            os.environ[key] = value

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

PLAYWRIGHT_KEY_MAP: dict[str, str] = {
    "control": "Control",
    "ctrl": "Control",
    "meta": "Meta",
    "super": "Meta",
    "command": "Meta",
    "cmd": "Meta",
    "alt": "Alt",
    "option": "Alt",
    "shift": "Shift",
    "return": "Enter",
    "enter": "Enter",
    "escape": "Escape",
    "esc": "Escape",
    "backspace": "Backspace",
    "delete": "Delete",
    "tab": "Tab",
    "space": "Space",
    "arrowup": "ArrowUp",
    "up": "ArrowUp",
    "arrowdown": "ArrowDown",
    "down": "ArrowDown",
    "arrowleft": "ArrowLeft",
    "left": "ArrowLeft",
    "arrowright": "ArrowRight",
    "right": "ArrowRight",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "home": "Home",
    "end": "End",
}


def map_key(key: str) -> str:
    """Normalize Gemini key names to PyAutoGUI key identifiers for macOS."""
    cleaned = key.strip()
    return KEY_MAP.get(cleaned.lower(), cleaned.lower())


def map_playwright_key(key: str) -> str:
    """Normalize Gemini key names to Playwright key identifiers."""
    cleaned = key.strip()
    return PLAYWRIGHT_KEY_MAP.get(cleaned.lower(), cleaned)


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


def _drag_endpoints(
    args: dict[str, Any],
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    """Extract and denormalize drag start and end points."""
    start_x_key = "start_x" if "start_x" in args else "x"
    start_y_key = "start_y" if "start_y" in args else "y"
    end_x_key = "end_x" if "end_x" in args else "destination_x"
    end_y_key = "end_y" if "end_y" in args else "destination_y"
    sx, sy = _denormalize_point(args, width, height, start_x_key, start_y_key)
    ex, ey = _denormalize_point(args, width, height, end_x_key, end_y_key)
    return sx, sy, ex, ey


def capture_screenshot_b64(cursor_pos: tuple[float, float] | None = None) -> str:
    """Capture the primary desktop monitor via mss and return base64-encoded JPEG."""
    with mss.mss() as sct:
        monitor = sct.monitors[1]
        raw = sct.grab(monitor)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    if cursor_pos is not None:
        rel_x = cursor_pos[0] - monitor.get("left", 0)
        rel_y = cursor_pos[1] - monitor.get("top", 0)
        if monitor.get("width", 0) > 0 and img.width != monitor["width"]:
            rel_x *= img.width / monitor["width"]
        if monitor.get("height", 0) > 0 and img.height != monitor["height"]:
            rel_y *= img.height / monitor["height"]
        img = draw_cursor_overlay(img, rel_x, rel_y)
    b64_str, _ = encode_pil_image(img)
    return b64_str


# ---------------------------------------------------------------------------
# Foreground Desktop Action Handlers (PyAutoGUI)
# ---------------------------------------------------------------------------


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


def _hid_click(sx: int, sy: int) -> None:
    """Move cursor with a real kCGEventMouseMoved event, pause, then press/release."""
    pyautogui.moveTo(sx, sy)
    if window_manager.Quartz is not None:
        ev_move = window_manager.Quartz.CGEventCreateMouseEvent(
            None,
            window_manager.Quartz.kCGEventMouseMoved,
            (sx, sy),
            window_manager.Quartz.kCGMouseButtonLeft,
        )
        window_manager.Quartz.CGEventPost(window_manager.Quartz.kCGHIDEventTap, ev_move)
        time.sleep(0.05)
    pyautogui.mouseDown(x=sx, y=sy, button="left")
    time.sleep(0.08)
    pyautogui.mouseUp(x=sx, y=sy, button="left")


def _handle_click(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    px, py = _denormalize_point(args, width, height)
    _hid_click(px, py)
    return {"status": "success", "x": px, "y": py}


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
    sx, sy, ex, ey = _drag_endpoints(args, width, height)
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


# ---------------------------------------------------------------------------
# Background Window Action Handlers (Quartz CGEventPostToPid)
# ---------------------------------------------------------------------------


def _window_point(args: dict[str, Any], bounds: dict[str, int]) -> tuple[int, int]:
    px, py = _denormalize_point(args, bounds["width"], bounds["height"])
    return bounds["x"] + px, bounds["y"] + py


def _execute_foreground_window_action(
    name: str,
    params: dict[str, Any],
    bounds: dict[str, int],
) -> dict[str, Any]:
    """Dispatch a window-cropped action to foreground PyAutoGUI at screen coordinates."""
    if name == "click":
        sx, sy = _window_point(params, bounds)
        _hid_click(sx, sy)
        return {"status": "success", "x": sx, "y": sy}

    fg_click_fns: dict[str, Callable[..., Any]] = {
        "double_click": pyautogui.doubleClick,
        "triple_click": pyautogui.tripleClick,
        "middle_click": pyautogui.middleClick,
        "right_click": pyautogui.rightClick,
    }
    if name in fg_click_fns:
        sx, sy = _window_point(params, bounds)
        fg_click_fns[name](x=sx, y=sy)
        return {"status": "success", "x": sx, "y": sy}

    if name in ("mouse_down", "mouse_up"):
        button = str(params.get("button", "left"))
        fn = pyautogui.mouseDown if name == "mouse_down" else pyautogui.mouseUp
        if "x" in params and "y" in params:
            sx, sy = _window_point(params, bounds)
            fn(x=sx, y=sy, button=button)
            return {"status": "success", "button": button, "x": sx, "y": sy}
        fn(button=button)
        return {"status": "success", "button": button}

    if name == "move":
        sx, sy = _window_point(params, bounds)
        pyautogui.moveTo(sx, sy)
        return {"status": "success", "x": sx, "y": sy}

    if name == "drag_and_drop":
        lx1, ly1, lx2, ly2 = _drag_endpoints(params, bounds["width"], bounds["height"])
        sx, sy = bounds["x"] + lx1, bounds["y"] + ly1
        ex, ey = bounds["x"] + lx2, bounds["y"] + ly2
        pyautogui.moveTo(sx, sy)
        pyautogui.dragTo(ex, ey, duration=0.4, button="left")
        return {"status": "success", "start": [sx, sy], "end": [ex, ey]}

    if name == "type":
        return _handle_type(params, bounds["width"], bounds["height"])

    if name == "press_key":
        return _handle_press_key(params, bounds["width"], bounds["height"])

    if name == "key_down":
        return _handle_key_down(params, bounds["width"], bounds["height"])

    if name == "key_up":
        return _handle_key_up(params, bounds["width"], bounds["height"])

    if name == "hotkey":
        return _handle_hotkey(params, bounds["width"], bounds["height"])

    if name == "scroll":
        if "x" in params and "y" in params:
            sx, sy = _window_point(params, bounds)
            pyautogui.moveTo(sx, sy)
        scroll_args = {k: v for k, v in params.items() if k not in ("x", "y")}
        return _handle_scroll(scroll_args, bounds["width"], bounds["height"])

    return {"status": "error", "error": f"Unsupported action: {name}"}


def execute_window_action(
    name: str,
    args: dict[str, Any] | None,
    pid: int,
    bounds: dict[str, int],
    focus_on_act: bool = False,
    window_id: int | None = None,
) -> dict[str, Any]:
    """Dispatch a desktop action to a window via foreground PyAutoGUI or Quartz CGEventPostToPid."""
    params = args or {}
    if name == "wait":
        return _handle_wait(params, bounds["width"], bounds["height"])

    if name == "take_screenshot":
        return {"status": "success"}

    if focus_on_act:
        window_manager.activate_app(pid)
        if window_id is not None:
            bounds = window_manager.get_window_bounds(window_id) or bounds
        return _execute_foreground_window_action(name, params, bounds)

    click_specs: dict[str, tuple[str, int]] = {
        "click": ("left", 1),
        "double_click": ("left", 2),
        "triple_click": ("left", 3),
        "middle_click": ("middle", 1),
        "right_click": ("right", 1),
    }
    if name in click_specs:
        button, count = click_specs[name]
        sx, sy = _window_point(params, bounds)
        window_manager.send_mouse_to_pid(pid, "click", sx, sy, button=button, click_count=count)
        return {"status": "success", "x": sx, "y": sy}

    if name in ("mouse_down", "mouse_up"):
        ev_type = "down" if name == "mouse_down" else "up"
        button = str(params.get("button", "left"))
        sx, sy = _window_point(params, bounds) if ("x" in params and "y" in params) else (bounds["x"], bounds["y"])
        window_manager.send_mouse_to_pid(pid, ev_type, sx, sy, button=button)
        return {"status": "success", "button": button, "x": sx, "y": sy}

    if name == "move":
        sx, sy = _window_point(params, bounds)
        window_manager.send_mouse_to_pid(pid, "move", sx, sy)
        return {"status": "success", "x": sx, "y": sy}

    if name == "drag_and_drop":
        lx1, ly1, lx2, ly2 = _drag_endpoints(params, bounds["width"], bounds["height"])
        sx, sy = bounds["x"] + lx1, bounds["y"] + ly1
        ex, ey = bounds["x"] + lx2, bounds["y"] + ly2
        window_manager.send_mouse_to_pid(pid, "move", sx, sy)
        window_manager.send_mouse_to_pid(pid, "down", sx, sy)
        window_manager.send_mouse_to_pid(pid, "drag", ex, ey)
        window_manager.send_mouse_to_pid(pid, "up", ex, ey)
        return {"status": "success", "start": [sx, sy], "end": [ex, ey]}

    if name == "type":
        text = str(params.get("text", ""))
        window_manager.send_text_to_pid(pid, text)
        if params.get("press_enter"):
            window_manager.send_key_to_pid(pid, "enter", is_down=True)
            window_manager.send_key_to_pid(pid, "enter", is_down=False)
        return {"status": "success", "typed_length": len(text)}

    if name == "press_key":
        key = str(params["key"])
        window_manager.send_key_to_pid(pid, key, is_down=True)
        window_manager.send_key_to_pid(pid, key, is_down=False)
        return {"status": "success", "key": key}

    if name in ("key_down", "key_up"):
        key = str(params["key"])
        window_manager.send_key_to_pid(pid, key, is_down=(name == "key_down"))
        return {"status": "success", "key": key}

    if name == "hotkey":
        keys = [str(k) for k in params.get("keys", [])]
        window_manager.send_hotkey_to_pid(pid, keys)
        return {"status": "success", "keys": keys}

    if name == "scroll":
        if "x" in params and "y" in params:
            sx, sy = _window_point(params, bounds)
            window_manager.send_mouse_to_pid(pid, "move", sx, sy)
        direction = str(params.get("direction", "down")).lower()
        magnitude = int(params.get("magnitude_in_pixels", params.get("magnitude", 300)))
        clicks = max(1, round(abs(magnitude) / 50))
        deltas = {"up": (0, clicks), "down": (0, -clicks), "left": (clicks, 0), "right": (-clicks, 0)}
        if direction not in deltas:
            return {"status": "error", "error": f"Unknown scroll direction: {direction}"}
        dx, dy = deltas[direction]
        window_manager.send_scroll_to_pid(pid, dx=dx, dy=dy)
        return {"status": "success", "direction": direction, "clicks": clicks}

    if name == "wait":
        return _handle_wait(params, bounds["width"], bounds["height"])

    if name == "take_screenshot":
        return {"status": "success"}

    return {"status": "error", "error": f"Unsupported action: {name}"}


# ---------------------------------------------------------------------------
# Background Browser Tab Action Handlers (Playwright CDP)
# ---------------------------------------------------------------------------


def select_cdp_page(
    browser: Any,
    tab_index: int = 0,
    tab_title: str | None = None,
) -> Any:
    """Select a Playwright Page from an existing CDP browser session."""
    pages = [page for ctx in browser.contexts for page in ctx.pages]
    if not pages:
        raise ValueError("No open tabs found in the CDP browser session.")

    if tab_title:
        query = tab_title.strip().lower()
        for page in pages:
            if query in (page.title() or "").lower():
                return page
        raise ValueError(f"No browser tab found with title containing {tab_title!r}")

    if tab_index < 0 or tab_index >= len(pages):
        raise ValueError(f"tab_index {tab_index} out of range (0..{len(pages) - 1})")
    return pages[tab_index]


def execute_browser_action(
    page: Any,
    name: str,
    args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dispatch a Computer Use action to a Playwright Page (works on background tabs)."""
    params = args or {}
    viewport = page.viewport_size or {"width": 1280, "height": 720}
    width = int(viewport["width"])
    height = int(viewport["height"])

    if name in ("click", "click_at"):
        px, py = _denormalize_point(params, width, height)
        page.mouse.click(px, py)
        return {"status": "success", "x": px, "y": py}

    if name == "double_click":
        px, py = _denormalize_point(params, width, height)
        page.mouse.dblclick(px, py)
        return {"status": "success", "x": px, "y": py}

    if name == "triple_click":
        px, py = _denormalize_point(params, width, height)
        page.mouse.click(px, py, click_count=3)
        return {"status": "success", "x": px, "y": py}

    if name in ("right_click", "middle_click"):
        px, py = _denormalize_point(params, width, height)
        btn = "right" if name == "right_click" else "middle"
        page.mouse.click(px, py, button=btn)
        return {"status": "success", "x": px, "y": py, "button": btn}

    if name in ("move", "hover_at"):
        px, py = _denormalize_point(params, width, height)
        page.mouse.move(px, py)
        return {"status": "success", "x": px, "y": py}

    if name in ("mouse_down", "mouse_up"):
        button = str(params.get("button", "left"))
        if "x" in params and "y" in params:
            px, py = _denormalize_point(params, width, height)
            page.mouse.move(px, py)
        if name == "mouse_down":
            page.mouse.down(button=button)
        else:
            page.mouse.up(button=button)
        return {"status": "success", "button": button}

    if name in ("type", "type_text_at"):
        if "x" in params and "y" in params:
            px, py = _denormalize_point(params, width, height)
            page.mouse.click(px, py)
        if params.get("clear_before_typing"):
            page.keyboard.press("Meta+a")
            page.keyboard.press("Backspace")
        text = str(params.get("text", ""))
        page.keyboard.type(text)
        if params.get("press_enter"):
            page.keyboard.press("Enter")
        return {"status": "success", "typed_length": len(text)}

    if name == "drag_and_drop":
        sx, sy, ex, ey = _drag_endpoints(params, width, height)
        page.mouse.move(sx, sy)
        page.mouse.down()
        page.mouse.move(ex, ey, steps=10)
        page.mouse.up()
        return {"status": "success", "start": [sx, sy], "end": [ex, ey]}

    if name in ("press_key", "key_down", "key_up"):
        key = map_playwright_key(str(params["key"]))
        if name == "press_key":
            page.keyboard.press(key)
        elif name == "key_down":
            page.keyboard.down(key)
        else:
            page.keyboard.up(key)
        return {"status": "success", "key": key}

    if name in ("hotkey", "key_combination"):
        raw_keys = params.get("keys", [])
        if isinstance(raw_keys, str):
            raw_keys = raw_keys.split("+")
        keys = [map_playwright_key(str(k)) for k in raw_keys if str(k).strip()]
        if keys:
            page.keyboard.press("+".join(keys))
        return {"status": "success", "keys": keys}

    if name in ("scroll", "scroll_at", "scroll_document"):
        if "x" in params and "y" in params:
            px, py = _denormalize_point(params, width, height)
            page.mouse.move(px, py)
        direction = str(params.get("direction", "down")).lower()
        magnitude = int(params.get("magnitude_in_pixels", params.get("magnitude", 300)))
        deltas = {
            "up": (0, -abs(magnitude)),
            "down": (0, abs(magnitude)),
            "left": (-abs(magnitude), 0),
            "right": (abs(magnitude), 0),
        }
        if direction not in deltas:
            return {"status": "error", "error": f"Unknown scroll direction: {direction}"}
        dx, dy = deltas[direction]
        page.mouse.wheel(dx, dy)
        return {"status": "success", "direction": direction, "delta": [dx, dy]}

    if name == "navigate":
        url = str(params["url"])
        page.goto(url)
        return {"status": "success", "url": url}

    if name == "go_back":
        page.go_back()
        return {"status": "success"}

    if name == "go_forward":
        page.go_forward()
        return {"status": "success"}

    if name == "wait_5_seconds":
        time.sleep(5)
        return {"status": "success", "waited_seconds": 5}

    if name == "wait":
        return _handle_wait(params, width, height)

    if name == "take_screenshot":
        return {"status": "success"}

    return {"status": "error", "error": f"Unsupported browser action: {name}"}


# ---------------------------------------------------------------------------
# Interactions API Loop
# ---------------------------------------------------------------------------


def build_function_responses(
    call_results: list[tuple[str, str, dict[str, Any]]],
    screenshot_b64: str,
    mime_type: str = "image/jpeg",
) -> list[dict[str, Any]]:
    """Build Interactions API function_result payloads with text status and screenshot."""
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
                        "mime_type": mime_type,
                    },
                ],
            }
        )
    return responses


def _extract_function_calls(interaction: Any) -> list[Any]:
    steps = getattr(interaction, "steps", None) or []
    return [step for step in steps if getattr(step, "type", None) == "function_call"]


def _run_loop(
    prompt: str,
    model: str,
    max_turns: int,
    delay: float,
    environment: str,
    capture_fn: Callable[[], str],
    execute_fn: Callable[[str, dict[str, Any]], dict[str, Any]],
) -> int:
    """Shared Observe-Think-Act loop for desktop, background window, and CDP browser modes."""
    _load_dotenv()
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

    client = genai.Client(api_key=api_key, http_options={"timeout": 60_000})
    tools = [{"type": "computer_use", "environment": environment}]

    initial_screenshot = capture_fn()
    next_input: Any = [
        {"type": "text", "text": prompt},
        {"type": "image", "data": initial_screenshot, "mime_type": "image/jpeg"},
    ]
    previous_interaction_id: str | None = None

    for turn in range(1, max_turns + 1):
        turn_start = time.monotonic()
        print(f"\n[Turn {turn}/{max_turns}] Querying {model} ({environment})...")
        create_kwargs: dict[str, Any] = {
            "model": model,
            "input": next_input,
            "tools": tools,
        }
        if previous_interaction_id is not None:
            create_kwargs["previous_interaction_id"] = previous_interaction_id

        interaction = client.interactions.create(**create_kwargs)
        previous_interaction_id = interaction.id
        turn_elapsed = time.monotonic() - turn_start
        print(f"[Turn {turn}/{max_turns}] Response received (took {turn_elapsed:.1f}s)")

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
                result = execute_fn(name, args)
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

        screenshot_b64 = capture_fn()
        next_input = build_function_responses(call_results, screenshot_b64)

    print(f"\n[Stopped] Reached max turns ({max_turns}).")
    return 0


def run_agent(
    prompt: str,
    model: str = DEFAULT_MODEL,
    max_turns: int = DEFAULT_MAX_TURNS,
    delay: float = DEFAULT_DELAY,
    app: str | None = None,
    window_title: str | None = None,
    focus_on_act: bool = False,
    cdp_url: str | None = None,
    tab_index: int = 0,
    tab_title: str | None = None,
    cursor_overlay: bool = True,
) -> int:
    """Run the agent in desktop, background-window (--app), or CDP browser (--cdp-url) mode."""
    if cdp_url:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(cdp_url)
            page = select_cdp_page(browser, tab_index=tab_index, tab_title=tab_title)
            print(f"[CDP] Attached to tab: {page.title()!r} ({page.url})")
            return _run_loop(
                prompt=prompt,
                model=model,
                max_turns=max_turns,
                delay=delay,
                environment="browser",
                capture_fn=lambda: base64.b64encode(page.screenshot(type="jpeg", quality=75)).decode("utf-8"),
                execute_fn=lambda name, args: execute_browser_action(page, name, args),
            )

    if app:
        win = window_manager.find_window(app, title_contains=window_title)
        window_id = win["window_id"]
        pid = win["pid"]
        if focus_on_act:
            window_manager.activate_app(pid)
            bounds = window_manager.get_window_bounds(window_id) or win["bounds"]
        else:
            bounds = win["bounds"]
        print(
            f"[Window] Targeting {win['owner']!r} (title={win['title']!r}, "
            f"id={window_id}, pid={pid}, bounds={bounds})"
        )

        def _capture_window() -> str:
            cpos = pyautogui.position() if cursor_overlay else None
            cur_bounds = window_manager.get_window_bounds(window_id) or bounds
            return window_manager.capture_window_b64(
                window_id,
                cursor_pos=cpos,
                bounds=cur_bounds,
            )[0]

        return _run_loop(
            prompt=prompt,
            model=model,
            max_turns=max_turns,
            delay=delay,
            environment="desktop",
            capture_fn=_capture_window,
            execute_fn=lambda name, args: execute_window_action(
                name, args, pid=pid, bounds=bounds, focus_on_act=focus_on_act, window_id=window_id
            ),
        )

    return _run_loop(
        prompt=prompt,
        model=model,
        max_turns=max_turns,
        delay=delay,
        environment="desktop",
        capture_fn=lambda: capture_screenshot_b64(
            cursor_pos=pyautogui.position() if cursor_overlay else None
        ),
        execute_fn=execute_desktop_action,
    )


def print_open_windows() -> int:
    """Print all normal-layer open windows and return 0."""
    for win in window_manager.list_windows():
        b = win["bounds"]
        bounds_str = f"({b['x']}, {b['y']}, {b['width']}x{b['height']})"
        print(f"{win['owner']} | {win['title']} | {win['window_id']} | {win['pid']} | {bounds_str}")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Gemini Computer Use macOS desktop, background-window, and CDP browser agent",
    )
    parser.add_argument(
        "prompt",
        nargs="?",
        help="Task instruction for the agent",
    )
    parser.add_argument(
        "--list-windows",
        action="store_true",
        help="Print all open windows (owner | title | window_id | pid | bounds) and exit",
    )
    parser.add_argument(
        "--app",
        default=None,
        help="Target a specific app window (even in the background) by name",
    )
    parser.add_argument(
        "--window-title",
        default=None,
        help="Optional substring filter when --app has multiple windows",
    )
    parser.add_argument(
        "--focus-on-act",
        action="store_true",
        help="Briefly activate the target app before sending input (for apps/games that ignore background events)",
    )
    parser.add_argument(
        "--cdp-url",
        default=None,
        help="Connect to an existing Chrome/Chromium via Playwright CDP (e.g. http://localhost:9222)",
    )
    parser.add_argument(
        "--tab-index",
        type=int,
        default=0,
        help="Browser tab index to control when using --cdp-url (default: 0)",
    )
    parser.add_argument(
        "--tab-title",
        default=None,
        help="Optional substring match to pick a specific browser tab when using --cdp-url",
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
    parser.add_argument(
        "--no-cursor-overlay",
        action="store_true",
        help="Disable drawing the red/white cursor position overlay on captured screenshots",
    )
    args = parser.parse_args(argv)
    if not args.list_windows and not args.prompt:
        parser.error("prompt is required unless --list-windows is specified")
    return args


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    if args.list_windows:
        return print_open_windows()
    return run_agent(
        prompt=args.prompt,
        model=args.model,
        max_turns=args.max_turns,
        delay=args.delay,
        app=args.app,
        window_title=args.window_title,
        focus_on_act=args.focus_on_act,
        cdp_url=args.cdp_url,
        tab_index=args.tab_index,
        tab_title=args.tab_title,
        cursor_overlay=not args.no_cursor_overlay,
    )


if __name__ == "__main__":
    raise SystemExit(main())
