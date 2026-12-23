"""Unit tests for the Gemini Computer Use macOS desktop agent."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import agent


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
        with patch.object(agent.pyautogui, "size", return_value=(1000, 1000)):
            yield

    def test_click(self) -> None:
        with patch.object(agent.pyautogui, "click") as mock_click:
            res = agent.execute_desktop_action("click", {"x": 500, "y": 250})
        mock_click.assert_called_once_with(x=500, y=250)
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
        assert decoded.startswith(b"\x89PNG\r\n\x1a\n")

    def test_build_function_responses_format(self) -> None:
        payloads = agent.build_function_responses(
            call_results=[
                ("call_123", "click", {"status": "success", "x": 500, "y": 500}),
            ],
            screenshot_b64="ZmFrZV9wbmc=",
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
            "data": "ZmFrZV9wbmc=",
            "mime_type": "image/png",
        }

    def test_missing_api_key_returns_error(self, monkeypatch, capsys) -> None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        rc = agent.run_agent("Open Stronghold 3")
        captured = capsys.readouterr()
        assert rc == 1
        assert "GEMINI_API_KEY" in captured.err
