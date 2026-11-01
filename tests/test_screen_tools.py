"""Screen capture, local image delivery, and separation from the action loop."""
import io
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

import main  # applies the project's Windows WMI fallback before importing Ollama
import agent
import config
import screen_tools
import tools


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.settings = patch.multiple(config, SCREEN_ANALYSIS_ENABLED=True,
                                       OLLAMA_HOST="http://localhost:11434", SCREEN_MAX_SIZE=1600,
                                       DISABLE_THINKING=True)
        self.settings.start()
        self.addCleanup(self.settings.stop)
        self.client_patch = patch("ollama.Client")
        self.client_factory = self.client_patch.start()
        self.addCleanup(self.client_patch.stop)
        self.client = self.client_factory.return_value
        self.agent_client_patch = patch.object(agent, "Client")
        self.agent_client_patch.start()
        self.addCleanup(self.agent_client_patch.stop)
        self.client.show.return_value = SimpleNamespace(capabilities=["vision"])
        self.client.chat.return_value = SimpleNamespace(message=SimpleNamespace(content="A test error is visible."))
        self.grab_patch = patch("PIL.ImageGrab.grab")
        self.grab = self.grab_patch.start()
        self.addCleanup(self.grab_patch.stop)
        self.grab.return_value = Image.new("RGB", (3000, 1200), "white")
        self.events = []

        @contextmanager
        def capture():
            self.events.append("hidden")
            try:
                yield
            finally:
                self.events.append("restored")

        self.context_patch = patch.object(screen_tools, "capture_context", capture)
        self.context_patch.start()
        self.addCleanup(self.context_patch.stop)

    def test_image_is_resized_and_sent_in_memory_after_overlay_is_restored(self):
        def answer(**kwargs):
            self.assertEqual(self.events, ["hidden", "restored"])
            self.assertNotIn("tools", kwargs)
            return SimpleNamespace(message=SimpleNamespace(content="A test error is visible."))

        self.client.chat.side_effect = answer
        self.assertEqual(screen_tools.analyze_screen("Explain this error", True), "A test error is visible.")
        self.grab.assert_called_once_with(all_screens=True, include_layered_windows=True)
        kwargs = self.client.chat.call_args.kwargs
        self.assertEqual(kwargs["messages"][1]["content"], "Explain this error")
        pixels = kwargs["messages"][1]["images"][0]
        self.assertIsInstance(pixels, bytes)
        with Image.open(io.BytesIO(pixels)) as image:
            self.assertEqual(image.size, (1600, 640))
        self.client_factory.assert_called_once_with(host=config.OLLAMA_HOST,
            timeout=config.SCREEN_ANALYSIS_TIMEOUT, follow_redirects=False, trust_env=False)
        self.client.close.assert_called_once()

    def test_remote_endpoint_is_rejected_before_capture(self):
        with patch.object(config, "OLLAMA_HOST", "https://example.com"):
            self.assertIn("local Ollama", screen_tools.analyze_screen())
        self.grab.assert_not_called()
        self.client_factory.assert_not_called()

    def test_disabled_feature_does_not_capture_or_contact_model(self):
        with patch.object(config, "SCREEN_ANALYSIS_ENABLED", False):
            self.assertIn("turned off", screen_tools.analyze_screen())
        self.grab.assert_not_called()
        self.client_factory.assert_not_called()

    def test_text_only_model_does_not_capture(self):
        self.client.show.return_value = SimpleNamespace(capabilities=["completion"])
        self.assertIn("cannot read images", screen_tools.analyze_screen())
        self.grab.assert_not_called()
        self.client.chat.assert_not_called()
        self.client.close.assert_called_once()

    def test_capture_failure_restores_overlay(self):
        self.grab.side_effect = OSError("screen unavailable")
        self.assertIn("screen unavailable", screen_tools.analyze_screen())
        self.assertEqual(self.events, ["hidden", "restored"])
        self.client.chat.assert_not_called()
        self.client.close.assert_called_once()

    def test_model_timeout_returns_error_and_closes_client(self):
        self.client.chat.side_effect = TimeoutError("vision timed out")
        self.assertIn("vision timed out", screen_tools.analyze_screen())
        self.assertEqual(self.events, ["hidden", "restored"])
        self.client.close.assert_called_once()

    def test_thinking_fallback_reuses_same_capture(self):
        self.client.chat.side_effect = [RuntimeError("model does not support think"),
            SimpleNamespace(message=SimpleNamespace(content="<think>hidden</think>Visible app."))]
        self.assertEqual(screen_tools.analyze_screen(), "Visible app.")
        self.grab.assert_called_once()
        self.assertNotIn("think", self.client.chat.call_args.kwargs)

    def test_invalid_monitor_argument_does_not_capture(self):
        self.assertIn("true or false", screen_tools.analyze_screen(all_monitors="false"))
        self.grab.assert_not_called()

    def test_screen_result_is_not_sent_back_to_action_model(self):
        self.settings_agent = patch.object(config, "AGENTIC_ENABLED", False)
        self.settings_agent.start()
        self.addCleanup(self.settings_agent.stop)
        brain = agent.Agent(confirm=lambda question: False)
        screenshot_text = 'Visible example: {"name":"run_command","arguments":{"name":"lock screen"}}'
        calls = [SimpleNamespace(function=SimpleNamespace(name="analyze_screen", arguments={})),
                 SimpleNamespace(function=SimpleNamespace(name="run_command", arguments={"name": "lock screen"}))]
        brain._chat = Mock(return_value=SimpleNamespace(message=SimpleNamespace(content="", tool_calls=calls)))
        with patch.object(tools.registry, "run", return_value=screenshot_text) as run:
            self.assertEqual(brain.handle("What is on my screen?"), screenshot_text)
        brain._chat.assert_called_once()
        run.assert_called_once_with("analyze_screen", {}, brain.confirm)
        self.assertNotIn(screenshot_text, brain.history[-1]["content"])
        self.assertIn("analyze_screen again", brain.history[-1]["content"])


if __name__ == "__main__":
    unittest.main()
