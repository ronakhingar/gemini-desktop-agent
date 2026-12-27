"""macOS background window discovery, capture, and PID-targeted input via Quartz."""

from __future__ import annotations

import base64
import io
import os
import subprocess
import tempfile
from typing import Any

import Quartz
from PIL import Image, ImageDraw

DEFAULT_MAX_WIDTH = 1280
DEFAULT_JPEG_QUALITY = 75

# macOS virtual keycodes (Carbon/HIToolbox Events.h)
VIRTUAL_KEYCODES: dict[str, int] = {
    "a": 0x00, "s": 0x01, "d": 0x02, "f": 0x03, "h": 0x04, "g": 0x05, "z": 0x06,
    "x": 0x07, "c": 0x08, "v": 0x09, "b": 0x0B, "q": 0x0C, "w": 0x0D, "e": 0x0E,
    "r": 0x0F, "y": 0x10, "t": 0x11, "1": 0x12, "2": 0x13, "3": 0x14, "4": 0x15,
    "6": 0x16, "5": 0x17, "=": 0x18, "9": 0x19, "7": 0x1A, "-": 0x1B, "8": 0x1C,
    "0": 0x1D, "]": 0x1E, "o": 0x1F, "u": 0x20, "[": 0x21, "i": 0x22, "p": 0x23,
    "return": 0x24, "enter": 0x24, "l": 0x25, "j": 0x26, "'": 0x27, "k": 0x28,
    ";": 0x29, "\\": 0x2A, ",": 0x2B, "/": 0x2C, "n": 0x2D, "m": 0x2E, ".": 0x2F,
    "tab": 0x30, "space": 0x31, "`": 0x32, "backspace": 0x33, "delete": 0x33,
    "escape": 0x35, "esc": 0x35,
    "command": 0x37, "cmd": 0x37, "meta": 0x37, "super": 0x37,
    "shift": 0x38, "capslock": 0x39, "option": 0x3A, "alt": 0x3A,
    "control": 0x3B, "ctrl": 0x3B,
    "f1": 0x7A, "f2": 0x78, "f3": 0x63, "f4": 0x76, "f5": 0x60, "f6": 0x61,
    "f7": 0x62, "f8": 0x64, "f9": 0x65, "f10": 0x6D, "f11": 0x67, "f12": 0x6F,
    "home": 0x73, "pageup": 0x74, "forwarddelete": 0x75, "end": 0x77, "pagedown": 0x79,
    "left": 0x7B, "arrowleft": 0x7B,
    "right": 0x7C, "arrowright": 0x7C,
    "down": 0x7D, "arrowdown": 0x7D,
    "up": 0x7E, "arrowup": 0x7E,
}

MODIFIER_FLAGS: dict[str, int] = {
    "command": Quartz.kCGEventFlagMaskCommand,
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "meta": Quartz.kCGEventFlagMaskCommand,
    "super": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift,
    "option": Quartz.kCGEventFlagMaskAlternate,
    "alt": Quartz.kCGEventFlagMaskAlternate,
    "control": Quartz.kCGEventFlagMaskControl,
    "ctrl": Quartz.kCGEventFlagMaskControl,
}


def list_windows() -> list[dict[str, Any]]:
    """Return normal-layer (kCGWindowLayer == 0) on-screen windows via Quartz."""
    raw_windows = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly,
        Quartz.kCGNullWindowID,
    )
    windows: list[dict[str, Any]] = []
    for win in raw_windows or []:
        if win.get("kCGWindowLayer", -1) != 0:
            continue
        raw_bounds = win.get("kCGWindowBounds") or {}
        width = int(raw_bounds.get("Width", 0))
        height = int(raw_bounds.get("Height", 0))
        if width <= 0 or height <= 0:
            continue
        windows.append(
            {
                "window_id": int(win["kCGWindowNumber"]),
                "pid": int(win["kCGWindowOwnerPID"]),
                "owner": str(win.get("kCGWindowOwnerName") or ""),
                "title": str(win.get("kCGWindowName") or ""),
                "bounds": {
                    "x": int(raw_bounds.get("X", 0)),
                    "y": int(raw_bounds.get("Y", 0)),
                    "width": width,
                    "height": height,
                },
            }
        )
    return windows


def find_window(app_name: str, title_contains: str | None = None) -> dict[str, Any]:
    """Find a window matching app_name (and optional title_contains), case-insensitively."""
    query = app_name.strip().lower()
    if not query:
        raise ValueError("app_name must be a non-empty string")

    title_query = title_contains.strip().lower() if title_contains else None
    candidates = list_windows()

    def _matches_title(win: dict[str, Any]) -> bool:
        if title_query is None:
            return True
        return title_query in (win.get("title") or "").lower()

    # Prefer exact owner match first, then substring match.
    exact = [w for w in candidates if w["owner"].lower() == query and _matches_title(w)]
    if exact:
        return exact[0]

    partial = [w for w in candidates if query in w["owner"].lower() and _matches_title(w)]
    if partial:
        return partial[0]

    title_msg = f" with title containing {title_contains!r}" if title_contains else ""
    raise ValueError(f"No open window found for app {app_name!r}{title_msg}")


def get_window_bounds(window_id: int) -> dict[str, int] | None:
    """Return the latest bounds dict for window_id, or None if not found."""
    for win in list_windows():
        if win["window_id"] == window_id:
            return win["bounds"]
    return None


def encode_pil_image(
    img: Image.Image,
    max_width: int = DEFAULT_MAX_WIDTH,
    quality: int = DEFAULT_JPEG_QUALITY,
) -> tuple[str, str]:
    """Resize img proportionally if wider than max_width and encode as JPEG."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    if max_width > 0 and img.width > max_width:
        ratio = max_width / img.width
        new_height = max(1, round(img.height * ratio))
        img = img.resize((max_width, new_height), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("utf-8"), "image/jpeg"


def _cgimage_to_pil(cg_image: Any) -> Image.Image:
    """Convert a Quartz CGImageRef into an RGB PIL.Image.Image."""
    width = int(Quartz.CGImageGetWidth(cg_image))
    height = int(Quartz.CGImageGetHeight(cg_image))
    bytes_per_row = int(Quartz.CGImageGetBytesPerRow(cg_image))
    data_provider = Quartz.CGImageGetDataProvider(cg_image)
    raw_data = Quartz.CGDataProviderCopyData(data_provider)
    if width <= 0 or height <= 0 or raw_data is None:
        raise ValueError("Invalid CGImage dimensions or data")
    return Image.frombuffer(
        "RGBA",
        (width, height),
        bytes(raw_data),
        "raw",
        "BGRA",
        bytes_per_row,
        1,
    ).convert("RGB")


def draw_cursor_overlay(img: Image.Image, rel_x: float, rel_y: float) -> Image.Image:
    """Draw a crisp red/white crosshair + circle at (rel_x, rel_y) if inside img bounds."""
    if not (0 <= rel_x < img.width and 0 <= rel_y < img.height):
        return img

    out = img.copy()
    draw = ImageDraw.Draw(out)
    cx, cy = int(rel_x), int(rel_y)
    r = 8
    cross = 12

    # White outer stroke for contrast on dark backgrounds, red inner stroke for light ones.
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline="white", width=3)
    draw.line((cx - cross, cy, cx + cross, cy), fill="white", width=3)
    draw.line((cx, cy - cross, cx, cy + cross), fill="white", width=3)

    draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline="red", width=1)
    draw.line((cx - cross, cy, cx + cross, cy), fill="red", width=1)
    draw.line((cx, cy - cross, cx, cy + cross), fill="red", width=1)
    return out


def capture_window_b64(
    window_id: int,
    max_width: int = DEFAULT_MAX_WIDTH,
    quality: int = DEFAULT_JPEG_QUALITY,
    cursor_pos: tuple[float, float] | None = None,
    bounds: dict[str, int] | None = None,
) -> tuple[str, int, int, str]:
    """Capture a window via in-process Quartz (with screencapture fallback) as JPEG."""
    img: Image.Image | None = None
    create_image = getattr(Quartz, "CGWindowListCreateImage", None)
    if create_image is not None:
        cg_image = create_image(
            Quartz.CGRectNull,
            Quartz.kCGWindowListOptionIncludingWindow,
            window_id,
            Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution,
        )
        if cg_image is not None:
            img = _cgimage_to_pil(cg_image)

    if img is None:
        fd, tmp_path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            subprocess.run(
                ["screencapture", "-l", str(window_id), "-x", "-o", tmp_path],
                check=True,
            )
            with Image.open(tmp_path) as loaded:
                img = loaded.convert("RGB")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    if cursor_pos is not None:
        win_bounds = bounds if bounds is not None else get_window_bounds(window_id)
        if win_bounds and win_bounds.get("width", 0) > 0 and win_bounds.get("height", 0) > 0:
            rel_x = cursor_pos[0] - win_bounds["x"]
            rel_y = cursor_pos[1] - win_bounds["y"]
            if img.width != win_bounds["width"]:
                rel_x *= img.width / win_bounds["width"]
            if img.height != win_bounds["height"]:
                rel_y *= img.height / win_bounds["height"]
            img = draw_cursor_overlay(img, rel_x, rel_y)

    if max_width > 0 and img.width > max_width:
        out_w = max_width
        out_h = max(1, round(img.height * (max_width / img.width)))
    else:
        out_w, out_h = img.width, img.height

    b64_str, mime_type = encode_pil_image(img, max_width=max_width, quality=quality)
    return b64_str, out_w, out_h, mime_type


def _mouse_event_constants(button: str, event_type: str) -> tuple[int, int]:
    btn = button.lower()
    if btn == "right":
        cg_button = Quartz.kCGMouseButtonRight
        type_map = {
            "down": Quartz.kCGEventRightMouseDown,
            "up": Quartz.kCGEventRightMouseUp,
            "drag": Quartz.kCGEventRightMouseDragged,
        }
    elif btn in ("middle", "center"):
        cg_button = Quartz.kCGMouseButtonCenter
        type_map = {
            "down": Quartz.kCGEventOtherMouseDown,
            "up": Quartz.kCGEventOtherMouseUp,
            "drag": Quartz.kCGEventOtherMouseDragged,
        }
    else:
        cg_button = Quartz.kCGMouseButtonLeft
        type_map = {
            "down": Quartz.kCGEventLeftMouseDown,
            "up": Quartz.kCGEventLeftMouseUp,
            "drag": Quartz.kCGEventLeftMouseDragged,
        }

    if event_type == "move":
        return Quartz.kCGEventMouseMoved, cg_button
    if event_type not in type_map:
        raise ValueError(f"Unsupported mouse event_type: {event_type!r}")
    return type_map[event_type], cg_button


def send_mouse_to_pid(
    pid: int,
    event_type: str,
    x: float,
    y: float,
    button: str = "left",
    click_count: int = 1,
) -> None:
    """Post a mouse event directly to pid without stealing foreground focus."""
    ev_type = event_type.lower()
    if ev_type == "click":
        for count in range(1, click_count + 1):
            send_mouse_to_pid(pid, "down", x, y, button=button, click_count=count)
            send_mouse_to_pid(pid, "up", x, y, button=button, click_count=count)
        return

    cg_type, cg_button = _mouse_event_constants(button, ev_type)
    event = Quartz.CGEventCreateMouseEvent(None, cg_type, (float(x), float(y)), cg_button)
    if click_count > 1:
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, click_count)
    Quartz.CGEventPostToPid(pid, event)


def send_scroll_to_pid(pid: int, dx: int = 0, dy: int = 0) -> None:
    """Post a scroll wheel event directly to pid."""
    event = Quartz.CGEventCreateScrollWheelEvent(
        None,
        Quartz.kCGScrollEventUnitLine,
        2,
        int(dy),
        int(dx),
    )
    Quartz.CGEventPostToPid(pid, event)


def send_key_to_pid(
    pid: int,
    key_name: str,
    is_down: bool = True,
    flags: int = 0,
) -> None:
    """Post a keyboard event directly to pid using Quartz.CGEventPostToPid."""
    cleaned = key_name.strip().lower()
    keycode = VIRTUAL_KEYCODES.get(cleaned)
    if keycode is not None:
        event = Quartz.CGEventCreateKeyboardEvent(None, keycode, is_down)
        if flags:
            Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPostToPid(pid, event)
        return

    if len(key_name) == 1:
        event = Quartz.CGEventCreateKeyboardEvent(None, 0, is_down)
        Quartz.CGEventKeyboardSetUnicodeString(event, len(key_name), key_name)
        if flags:
            Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPostToPid(pid, event)
        return

    raise ValueError(f"Unsupported key for background PID dispatch: {key_name!r}")


def send_text_to_pid(pid: int, text: str) -> None:
    """Type a string directly to pid via Unicode Quartz keyboard events."""
    for ch in text:
        for is_down in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(None, 0, is_down)
            Quartz.CGEventKeyboardSetUnicodeString(event, 1, ch)
            Quartz.CGEventPostToPid(pid, event)


def send_hotkey_to_pid(pid: int, keys: list[str]) -> None:
    """Send a modifier+key combination directly to pid."""
    if not keys:
        return
    flags = 0
    non_modifiers: list[str] = []
    for k in keys:
        mod_flag = MODIFIER_FLAGS.get(k.strip().lower())
        if mod_flag is not None:
            flags |= mod_flag
        else:
            non_modifiers.append(k)

    targets = non_modifiers or keys[-1:]
    for k in targets:
        send_key_to_pid(pid, k, is_down=True, flags=flags)
        send_key_to_pid(pid, k, is_down=False, flags=flags)


def activate_app(pid: int) -> None:
    """Bring the application with the given PID to the foreground (only for --focus-on-act)."""
    try:
        import AppKit

        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app is not None:
            app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
            return
    except ImportError:
        pass

    subprocess.run(
        [
            "osascript",
            "-e",
            f'tell application "System Events" to set frontmost of first process whose unix id is {int(pid)} to true',
        ],
        check=False,
    )
