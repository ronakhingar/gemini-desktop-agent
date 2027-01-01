"""Unit tests for the Gemini Computer Use macOS desktop agent."""

from __future__ import annotations

import base64
import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

import agent
import window_manager


class TestDenormalize:
    """Boundary and scaling tests for 0-999 -> logical screen points."""

    def test_denormalize_x_boundaries(self) -> None:
        width = 1920
        assert agent.denormalize_x(0, width) == 0
        assert agent.denormalize_x(500, width) == 960
        assert agent.denormalize_x(999, width) == 1918
        assert 0 <= agent.denormalize_x(999, width) < width

    def test_denormalize_y_boundaries(self) -> None:
        height = 1080
        assert agent.denormalize_y(0, height) == 0
        assert agent.denormalize_y(500, height) == 540
        assert agent.denormalize_y(999, height) == 1078
        assert 0 <= agent.denormalize_y(999, height) < height

    def test_denormalize_clamps_out_of_range(self) -> None:
        assert agent.denormalize_x(-50, 1440) == 0
        assert agent.denormalize_x(1500, 1440) == 1439
        assert agent.denormalize_y(-1, 900) == 0
        assert agent.denormalize_y(1000, 900) == 899

    def test_denormalize_rejects_non_positive_dimension(self) -> None:
        with pytest.raises(ValueError):
            agent.denormalize_x(500, 0)
        with pytest.raises(ValueError):
            agent.denormalize_y(500, -10)


class TestActionDispatch:
    """Dispatch tests with mocked PyAutoGUI and time.sleep."""

    @pytest.fixture(autouse=True)
    def mock_screen_size(self):
        with (
            patch.object(agent.pyautogui, "size", return_value=(1000, 1000)),
            patch.object(agent.window_manager, "Quartz", None),
        ):
            yield

    def test_click(self) -> None:
        with (
            patch.object(agent.pyautogui, "moveTo") as mock_move,
            patch.object(agent.pyautogui, "mouseDown") as mock_down,
            patch.object(agent.pyautogui, "mouseUp") as mock_up,
            patch.object(agent.time, "sleep"),
        ):
            res = agent.execute_desktop_action("click", {"x": 500, "y": 250})
        mock_move.assert_called_once_with(500, 250)
        mock_down.assert_called_once_with(x=500, y=250, button="left")
        mock_up.assert_called_once_with(x=500, y=250, button="left")
        assert res == {"status": "success", "x": 500, "y": 250}

    def test_right_click(self) -> None:
        with patch.object(agent.pyautogui, "rightClick") as mock_rclick:
            res = agent.execute_desktop_action("right_click", {"x": 100, "y": 900})
        mock_rclick.assert_called_once_with(x=100, y=900)
        assert res == {"status": "success", "x": 100, "y": 900}

    def test_type(self) -> None:
        with (
            patch.object(agent.pyautogui, "write") as mock_write,
            patch.object(agent.pyautogui, "press") as mock_press,
        ):
            res = agent.execute_desktop_action(
                "type",
                {"text": "Stronghold 3", "press_enter": True},
            )
        mock_write.assert_called_once_with("Stronghold 3", interval=0.02)
        mock_press.assert_called_once_with("enter")
        assert res == {"status": "success", "typed_length": 12}

    def test_drag_and_drop(self) -> None:
        with (
            patch.object(agent.pyautogui, "moveTo") as mock_move,
            patch.object(agent.pyautogui, "dragTo") as mock_drag,
        ):
            res = agent.execute_desktop_action(
                "drag_and_drop",
                {"start_x": 100, "start_y": 200, "end_x": 600, "end_y": 700},
            )
        mock_move.assert_called_once_with(100, 200)
        mock_drag.assert_called_once_with(600, 700, duration=0.4, button="left")
        assert res == {"status": "success", "start": [100, 200], "end": [600, 700]}

    def test_hotkey(self) -> None:
        with patch.object(agent.pyautogui, "hotkey") as mock_hotkey:
            res = agent.execute_desktop_action("hotkey", {"keys": ["Meta", "c"]})
        mock_hotkey.assert_called_once_with("command", "c")
        assert res == {"status": "success", "keys": ["command", "c"]}

    def test_scroll(self) -> None:
        with (
            patch.object(agent.pyautogui, "moveTo") as mock_move,
            patch.object(agent.pyautogui, "scroll") as mock_scroll,
        ):
            res = agent.execute_desktop_action(
                "scroll",
                {"x": 500, "y": 500, "direction": "down", "magnitude_in_pixels": 300},
            )
        mock_move.assert_called_once_with(500, 500)
        mock_scroll.assert_called_once_with(-6)
        assert res == {"status": "success", "direction": "down", "clicks": 6}

    def test_wait(self) -> None:
        with patch.object(agent.time, "sleep") as mock_sleep:
            res = agent.execute_desktop_action("wait", {"seconds": 2.5})
        mock_sleep.assert_called_once_with(2.5)
        assert res == {"status": "success", "waited_seconds": 2.5}

    def test_take_screenshot(self) -> None:
        res = agent.execute_desktop_action("take_screenshot", {})
        assert res == {"status": "success"}

    def test_unsupported_action(self) -> None:
        res = agent.execute_desktop_action("nonexistent_action", {})
        assert res["status"] == "error"


class TestScreenshotsAndResponses:
    """Tests for mss screenshot encoding and function_result formatting."""

    def test_capture_screenshot_b64_with_mock_mss(self) -> None:
        fake_raw = SimpleNamespace(
            size=(2, 2),
            bgra=b"\x00\x00\xff\xff" * 4,
        )
        fake_sct = MagicMock()
        fake_sct.monitors = [None, {"top": 0, "left": 0, "width": 2, "height": 2}]
        fake_sct.grab.return_value = fake_raw
        fake_ctx = MagicMock()
        fake_ctx.__enter__.return_value = fake_sct
        fake_ctx.__exit__.return_value = False

        with patch.object(agent.mss, "mss", return_value=fake_ctx):
            b64_str = agent.capture_screenshot_b64()

        decoded = base64.b64decode(b64_str)
        assert decoded.startswith(b"\xff\xd8\xff")

    def test_encode_pil_image_downscales_and_encodes_jpeg(self) -> None:
        large_img = Image.new("RGBA", (2560, 1600), color=(20, 40, 60, 255))
        b64_str, mime_type = agent.encode_pil_image(large_img, max_width=1280, quality=75)
        assert mime_type == "image/jpeg"
        decoded = Image.open(io.BytesIO(base64.b64decode(b64_str)))
        assert decoded.format == "JPEG"
        assert decoded.size == (1280, 800)

        small_img = Image.new("RGB", (800, 600), color=(10, 20, 30))
        b64_small, mime_small = agent.encode_pil_image(small_img, max_width=1280, quality=75)
        assert mime_small == "image/jpeg"
        decoded_small = Image.open(io.BytesIO(base64.b64decode(b64_small)))
        assert decoded_small.size == (800, 600)

    def test_build_function_responses_format(self) -> None:
        payloads = agent.build_function_responses(
            call_results=[
                ("call_123", "click", {"status": "success", "x": 500, "y": 500}),
            ],
            screenshot_b64="ZmFrZV9qcGVn",
        )
        assert len(payloads) == 1
        item = payloads[0]
        assert item["type"] == "function_result"
        assert item["call_id"] == "call_123"
        assert item["name"] == "click"
        assert len(item["result"]) == 2

        text_part, img_part = item["result"]
        assert text_part["type"] == "text"
        assert json.loads(text_part["text"]) == {"status": "success", "x": 500, "y": 500}
        assert img_part == {
            "type": "image",
            "data": "ZmFrZV9qcGVn",
            "mime_type": "image/jpeg",
        }

    def test_missing_api_key_returns_error(self, monkeypatch, capsys) -> None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.setattr(agent, "_load_dotenv", lambda *a, **kw: None)
        rc = agent.run_agent("Open Stronghold 3")
        captured = capsys.readouterr()
        assert rc == 1
        assert "GEMINI_API_KEY" in captured.err

    def test_load_dotenv(self, tmp_path, monkeypatch) -> None:
        env_file = tmp_path / ".env"
        env_file.write_text(
            "# comment\n\nGEMINI_API_KEY='test-key-123'\nOTHER_VAR=\"hello\"\n",
            encoding="utf-8",
        )
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("OTHER_VAR", raising=False)

        agent._load_dotenv(env_file)
        assert agent.os.environ["GEMINI_API_KEY"] == "test-key-123"
        assert agent.os.environ["OTHER_VAR"] == "hello"

        # Existing GEMINI_API_KEY should not be overwritten
        monkeypatch.setenv("GEMINI_API_KEY", "existing-key")
        env_file.write_text("GEMINI_API_KEY=new-key\n", encoding="utf-8")
        agent._load_dotenv(env_file)
        assert agent.os.environ["GEMINI_API_KEY"] == "existing-key"


class TestWindowManager:
    """Unit tests for Quartz window discovery, capture, and PID-targeted input."""

    SAMPLE_WINDOWS = [
        {
            "window_id": 101,
            "pid": 2001,
            "owner": "Google Chrome",
            "title": "Docs - Roadmap",
            "bounds": {"x": 100, "y": 50, "width": 1000, "height": 800},
        },
        {
            "window_id": 102,
            "pid": 2001,
            "owner": "Google Chrome",
            "title": "GitHub - Issues",
            "bounds": {"x": 120, "y": 70, "width": 1000, "height": 800},
        },
        {
            "window_id": 205,
            "pid": 3005,
            "owner": "CrossOver",
            "title": "Stronghold 3",
            "bounds": {"x": 0, "y": 0, "width": 1280, "height": 720},
        },
    ]

    def test_find_window_exact_and_partial(self) -> None:
        with patch.object(window_manager, "list_windows", return_value=self.SAMPLE_WINDOWS):
            win = window_manager.find_window("crossover")
            assert win["window_id"] == 205

            chrome = window_manager.find_window("chrome", title_contains="github")
            assert chrome["window_id"] == 102

    def test_find_window_raises_when_missing(self) -> None:
        with patch.object(window_manager, "list_windows", return_value=self.SAMPLE_WINDOWS):
            with pytest.raises(ValueError, match="No open window found"):
                window_manager.find_window("NonExistentApp")

    def test_capture_window_b64_quartz_in_process(self) -> None:
        fake_cg_image = object()
        # 4x3 BGRA buffer (blue=10, green=20, red=30, alpha=255)
        raw_bgra = b"\x0a\x14\x1e\xff" * (4 * 3)
        with (
            patch.object(window_manager.Quartz, "CGWindowListCreateImage", return_value=fake_cg_image) as mock_create,
            patch.object(window_manager.Quartz, "CGImageGetWidth", return_value=4),
            patch.object(window_manager.Quartz, "CGImageGetHeight", return_value=3),
            patch.object(window_manager.Quartz, "CGImageGetBytesPerRow", return_value=16),
            patch.object(window_manager.Quartz, "CGImageGetDataProvider", return_value=object()),
            patch.object(window_manager.Quartz, "CGDataProviderCopyData", return_value=raw_bgra),
            patch.object(window_manager.subprocess, "run") as mock_subproc,
        ):
            b64_str, w, h, mime_type = window_manager.capture_window_b64(101)

        mock_create.assert_called_once()
        mock_subproc.assert_not_called()
        assert (w, h, mime_type) == (4, 3, "image/jpeg")
        decoded = Image.open(io.BytesIO(base64.b64decode(b64_str)))
        assert decoded.format == "JPEG"
        assert decoded.size == (4, 3)

    def test_capture_window_b64_fallback_screencapture(self) -> None:
        buf = io.BytesIO()
        Image.new("RGB", (4, 3), color=(10, 20, 30)).save(buf, format="PNG")
        png_bytes = buf.getvalue()

        def fake_run(cmd, check=True):
            assert cmd[0] == "screencapture"
            assert cmd[1:3] == ["-l", "101"]
            out_path = cmd[-1]
            with open(out_path, "wb") as f:
                f.write(png_bytes)

        with (
            patch.object(window_manager.Quartz, "CGWindowListCreateImage", return_value=None),
            patch.object(window_manager.subprocess, "run", side_effect=fake_run),
        ):
            b64_str, w, h, mime_type = window_manager.capture_window_b64(101)

        assert (w, h, mime_type) == (4, 3, "image/jpeg")
        decoded = Image.open(io.BytesIO(base64.b64decode(b64_str)))
        assert decoded.format == "JPEG"
        assert decoded.size == (4, 3)


    def test_draw_cursor_overlay_inside_and_outside(self) -> None:
        base_img = Image.new("RGB", (100, 80), color=(0, 0, 0))

        # Outside bounds -> returns img unchanged
        outside = window_manager.draw_cursor_overlay(base_img, -1, 40)
        assert outside is base_img
        outside_max = window_manager.draw_cursor_overlay(base_img, 100, 40)
        assert outside_max is base_img

        # Inside bounds -> draws on a copy, leaving original untouched
        drawn = window_manager.draw_cursor_overlay(base_img, 50, 40)
        assert drawn is not base_img
        assert base_img.getpixel((50, 40)) == (0, 0, 0)
        # Center crosshair pixel should be painted (red/white)
        assert drawn.getpixel((50, 40)) != (0, 0, 0)


class TestBackgroundDispatch:
    """Unit tests for background window (CGEventPostToPid) and CDP browser dispatch."""

    def test_execute_window_action_click_and_focus_on_act(self) -> None:
        bounds = {"x": 100, "y": 50, "width": 1000, "height": 500}
        with (
            patch.object(window_manager, "send_mouse_to_pid") as mock_mouse,
            patch.object(window_manager, "activate_app") as mock_activate,
        ):
            res = agent.execute_window_action(
                "click",
                {"x": 500, "y": 500},
                pid=4242,
                bounds=bounds,
                focus_on_act=False,
            )
        mock_activate.assert_not_called()
        mock_mouse.assert_called_once_with(4242, "click", 600, 300, button="left", click_count=1)
        assert res == {"status": "success", "x": 600, "y": 300}

        refreshed_bounds = {"x": 200, "y": 100, "width": 1000, "height": 500}
        with (
            patch.object(window_manager, "Quartz", None),
            patch.object(window_manager, "send_mouse_to_pid") as mock_mouse2,
            patch.object(window_manager, "activate_app") as mock_activate2,
            patch.object(window_manager, "get_window_bounds", return_value=refreshed_bounds) as mock_bounds,
            patch.object(agent.pyautogui, "moveTo") as mock_move,
            patch.object(agent.pyautogui, "mouseDown") as mock_down,
            patch.object(agent.pyautogui, "mouseUp") as mock_up,
            patch.object(agent.time, "sleep") as mock_sleep,
        ):
            res_fg = agent.execute_window_action(
                "click",
                {"x": 500, "y": 500},
                pid=4242,
                bounds=bounds,
                focus_on_act=True,
                window_id=999,
            )
        mock_activate2.assert_called_once_with(4242)
        mock_bounds.assert_called_once_with(999)
        mock_mouse2.assert_not_called()
        # 500/1000 * 1000 = 500; 500/1000 * 500 = 250 -> (200+500, 100+250) = (700, 350)
        mock_move.assert_called_once_with(700, 350)
        mock_down.assert_called_once_with(x=700, y=350, button="left")
        mock_sleep.assert_called_once_with(0.08)
        mock_up.assert_called_once_with(x=700, y=350, button="left")
        assert res_fg == {"status": "success", "x": 700, "y": 350}

    def test_execute_window_action_type_and_hotkey(self) -> None:
        bounds = {"x": 0, "y": 0, "width": 1000, "height": 1000}
        with (
            patch.object(window_manager, "send_text_to_pid") as mock_text,
            patch.object(window_manager, "send_key_to_pid") as mock_key,
            patch.object(window_manager, "send_hotkey_to_pid") as mock_hotkey,
        ):
            res_type = agent.execute_window_action(
                "type",
                {"text": "hi", "press_enter": True},
                pid=99,
                bounds=bounds,
            )
            res_hk = agent.execute_window_action(
                "hotkey",
                {"keys": ["command", "c"]},
                pid=99,
                bounds=bounds,
            )
        mock_text.assert_called_once_with(99, "hi")
        assert mock_key.call_count == 2
        mock_hotkey.assert_called_once_with(99, ["command", "c"])
        assert res_type == {"status": "success", "typed_length": 2}
        assert res_hk == {"status": "success", "keys": ["command", "c"]}

    def test_send_mouse_to_pid_posts_quartz_event(self) -> None:
        fake_event = object()
        with (
            patch.object(window_manager.Quartz, "CGEventCreateMouseEvent", return_value=fake_event) as mock_create,
            patch.object(window_manager.Quartz, "CGEventPostToPid") as mock_post,
        ):
            window_manager.send_mouse_to_pid(1234, "click", 250, 300)
        assert mock_create.call_count == 2
        assert mock_post.call_count == 2
        mock_post.assert_called_with(1234, fake_event)

    def test_select_cdp_page_and_execute_browser_action(self) -> None:
        page0 = MagicMock()
        page0.title.return_value = "Inbox"
        page1 = MagicMock()
        page1.title.return_value = "GitHub - Pull Requests"
        page1.viewport_size = {"width": 1000, "height": 500}
        browser = SimpleNamespace(contexts=[SimpleNamespace(pages=[page0, page1])])

        selected = agent.select_cdp_page(browser, tab_title="github")
        assert selected is page1

        res = agent.execute_browser_action(selected, "click_at", {"x": 500, "y": 500})
        page1.mouse.click.assert_called_once_with(500, 250)
        assert res == {"status": "success", "x": 500, "y": 250}


class TestCliFlags:
    """Tests for CLI flag parsing and --list-windows."""

    def test_list_windows_flag_prints_and_exits_zero(self, capsys) -> None:
        sample = [
            {
                "window_id": 77,
                "pid": 888,
                "owner": "TextEdit",
                "title": "Notes.txt",
                "bounds": {"x": 10, "y": 20, "width": 600, "height": 400},
            }
        ]
        with patch.object(window_manager, "list_windows", return_value=sample):
            rc = agent.main(["--list-windows"])
        captured = capsys.readouterr()
        assert rc == 0
        assert "TextEdit | Notes.txt | 77 | 888 | (10, 20, 600x400)" in captured.out

    def test_parse_app_and_cdp_flags(self) -> None:
        args_app = agent.parse_args(
            ["--app", "CrossOver", "--window-title", "Stronghold", "--focus-on-act", "Click play"]
        )
        assert args_app.app == "CrossOver"
        assert args_app.window_title == "Stronghold"
        assert args_app.focus_on_act is True
        assert args_app.prompt == "Click play"

        args_cdp = agent.parse_args(
            ["--cdp-url", "http://localhost:9222", "--tab-index", "2", "--tab-title", "Docs", "Scroll"]
        )
        assert args_cdp.cdp_url == "http://localhost:9222"
        assert args_cdp.tab_index == 2
        assert args_cdp.tab_title == "Docs"
        assert args_cdp.prompt == "Scroll"

    def test_default_model_is_gemini_4_hydrogen(self) -> None:
        assert agent.DEFAULT_MODEL == "gemini-4-hydrogen"
        args = agent.parse_args(["Open Calculator"])
        assert args.model == "gemini-4-hydrogen"
        assert args.no_cursor_overlay is False

    def test_no_cursor_overlay_flag(self) -> None:
        args = agent.parse_args(["--no-cursor-overlay", "Open Calculator"])
        assert args.no_cursor_overlay is True
