"""Behavior checks: planning, verification, bounded actions, cancellation and consent."""
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import main
import agent
import attachments
import config
import tools


def response(text="", calls=()):
    return NS(message=NS(content=text, tool_calls=[NS(function=NS(name=name, arguments=args)) for name, args in calls]))


class AgentTests(unittest.TestCase):
    def setUp(self):
        client = patch.object(agent, "Client")
        client.start()
        self.addCleanup(client.stop)

    def brain(self, steps=()):
        brain = agent.Agent(confirm=lambda question: False)
        brain._make_plan = Mock(return_value=list(steps))
        brain._request = Mock(return_value=response("Both steps were completed and checked."))
        return brain

    def test_plan_executes_in_order_and_only_checks_off_verified_steps(self):
        events = []
        brain = self.brain([agent.TaskStep("Inspect usage", "CPU usage returned"),
                            agent.TaskStep("Save note", "Note saved")])
        brain.on_event = lambda kind, name, detail: events.append((kind, detail))
        brain._chat = Mock(side_effect=[response(calls=[("system_status", {})]), response("CPU is idle."),
                                          response(calls=[("take_note", {"text": "CPU checked"})]), response("Note saved.")])
        brain._verify = Mock(return_value={"verdict": "passed", "reason": "Confirmed by tool result."})
        with patch.object(tools.registry, "run", side_effect=["CPU 3 percent.", "Saved to notes."]) as run:
            brain.handle("Check usage, then save a note")
        self.assertEqual([c.args[0] for c in run.call_args_list], ["system_status", "take_note"])
        self.assertEqual([step.status for step in brain.plan], ["completed", "completed"])
        self.assertEqual(brain._verify.call_count, 2)
        self.assertTrue(any(kind == "plan" and detail[0]["status"] == "in_progress" for kind, detail in events if detail))

    def test_failed_check_blocks_later_steps(self):
        brain = self.brain([agent.TaskStep("Inspect", "Evidence"), agent.TaskStep("Act", "Evidence")])
        brain._chat = Mock(return_value=response("I cannot access that app."))
        brain._verify = Mock(return_value={"verdict": "blocked", "reason": "No available tool can do this."})
        with patch.object(tools.registry, "run") as run:
            result = brain.handle("Inspect an unsupported app and change it")
        run.assert_not_called()
        self.assertEqual([s.status for s in brain.plan], ["blocked", "blocked"])
        self.assertIn("Completed 0 of 2", result)

    def test_denial_stops_batch_and_is_never_retried(self):
        brain = self.brain([agent.TaskStep("Close app", "Closed")])
        brain._chat = Mock(return_value=response(calls=[("close_app", {"name": "notepad"}), ("take_note", {"text": "x"})]))
        with patch.object(tools.registry, "run", return_value="The user said no, so nothing was done.") as run:
            result = brain.handle("Close notepad")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(brain.plan[0].status, "blocked")
        self.assertIn("user said no", result)

    def test_retry_does_not_duplicate_successful_side_effect(self):
        brain = self.brain([agent.TaskStep("Save note", "Check note")])
        brain._chat = Mock(side_effect=[response(calls=[("take_note", {"text": "one"})]), response("Saved."),
                                          response(calls=[("take_note", {"text": "one"})]), response("Already saved.")])
        brain._verify = Mock(side_effect=[{"verdict": "retry", "reason": "Recheck the result."},
                                           {"verdict": "passed", "reason": "Verified existing result."}])
        with patch.object(tools.registry, "run", return_value="Saved to notes.") as run:
            brain.handle("Save a note")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(brain.plan[0].status, "completed")

    def test_total_budget_applies_inside_a_batch(self):
        brain = self.brain()
        brain._chat = Mock(return_value=response(calls=[("system_status", {})] * 7))
        with patch.object(config, "MAX_TOOL_STEPS", 2), patch.object(tools.registry, "run", return_value="CPU idle") as run:
            result = brain.handle("Check status")
        self.assertEqual(run.call_count, 2)
        self.assertIn("action limit", result)

    def test_cancellation_between_calls_prevents_remaining_actions(self):
        brain = self.brain()
        cancelled = False
        brain.cancelled = lambda: cancelled
        brain._chat = Mock(return_value=response(calls=[("system_status", {}), ("take_note", {"text": "x"})]))

        def perform(*args):
            nonlocal cancelled
            cancelled = True
            return "CPU idle"

        with patch.object(tools.registry, "run", side_effect=perform) as run:
            result = brain.handle("Check then note")
        self.assertEqual(run.call_count, 1)
        self.assertIn("Stopped", result)

    def test_json_example_cannot_execute_a_tool(self):
        brain = self.brain()
        text = 'Example: {"name":"run_command","arguments":{"name":"lock screen"}}'
        brain._chat = Mock(return_value=response(text))
        with patch.object(tools.registry, "run") as run:
            self.assertEqual(brain.handle("Explain JSON"), text)
        run.assert_not_called()

    def test_images_reach_the_vision_model_without_entering_history(self):
        from PIL import Image
        brain = self.brain()
        brain.client.show = Mock(return_value=NS(capabilities=["vision"]))
        brain._chat = Mock(return_value=response("A red square."))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "image.png"
            Image.new("RGB", (20, 20), "red").save(path)
            brain.handle("Describe this", [str(path)])
        message = brain._chat.call_args.args[0][-1]
        self.assertIsInstance(message["images"][0], bytes)
        self.assertEqual(brain._model, config.VISION_MODEL)
        self.assertNotIn("images", brain.history[-2])

    def test_negative_and_uncertain_confirmations_are_rejected(self):
        for text in (None, "", "do not restart", "not sure", "I am not okay with that", "yes but wait", "do"):
            with self.subTest(text=text):
                self.assertFalse(main.is_yes(text))
        for text in ("yes", "Yes, please!", "okay", "go ahead", "yes Jarvis"):
            self.assertTrue(main.is_yes(text))

    def test_invalid_tool_arguments_never_reach_confirmation_or_function(self):
        ask = Mock()
        with patch.object(tools, "close_app"):
            result = tools.registry.run("close_app", {"name": ["notepad"]}, ask)
        self.assertIn("must be a string", result)
        ask.assert_not_called()

    def test_explicit_multi_part_request_requires_a_checklist(self):
        brain = agent.Agent(confirm=lambda question: False)
        brain._json = Mock(return_value={"needs_plan": True, "steps": [
            {"title": "Check usage", "check": "Usage returned"}, {"title": "Save note", "check": "Note exists"}]})
        plan = brain._make_plan({"role": "user", "content": "Check CPU, then save a note"})
        schema = brain._json.call_args.args[1]
        self.assertTrue(schema["properties"]["needs_plan"]["const"])
        self.assertEqual(len(plan), 2)

    def test_note_check_reads_actual_file_instead_of_believing_success_text(self):
        brain = self.brain()
        with tempfile.TemporaryDirectory() as folder, patch.object(config, "NOTES_FILE", Path(folder) / "missing.md"):
            outcome = agent.Outcome("Saved", [{"tool": "take_note", "arguments": {"text": "important"}, "result": "Saved."}])
            check = brain._verify({"content": "Save a note"}, agent.TaskStep("Save", "Note exists"), outcome)
        self.assertEqual(check["verdict"], "retry")
        self.assertIn("could not be found", check["reason"])
        brain._request.assert_not_called()

    def test_long_tool_loop_retains_the_current_request(self):
        brain = self.brain()
        brain.history = [{"role": role, "content": "old exchange"} for role in ["user", "assistant"] * 4]
        seen = []

        def answer(messages):
            seen.append([dict(message) for message in messages])
            return response(calls=[("system_status", {})]) if len(seen) <= 5 else response("Finished")

        brain._chat = Mock(side_effect=answer)
        with patch.object(tools.registry, "run", return_value="CPU idle"):
            brain.handle("THE CURRENT REQUEST")
        for messages in seen:
            self.assertTrue(any(m.get("content") == "THE CURRENT REQUEST" for m in messages))

    def test_tools_for_later_steps_cannot_run_early(self):
        brain = self.brain([agent.TaskStep("Check CPU", "CPU returned", tools=["system_status"])])
        brain._chat = Mock(side_effect=[response(calls=[("take_note", {"text": "too early"}), ("system_status", {})]),
                                          response("CPU checked")])
        brain._verify = Mock(return_value={"verdict": "passed", "reason": "CPU returned"})
        with patch.object(tools.registry, "run", return_value="CPU idle") as run:
            brain.handle("Check CPU, then save a note")
        run.assert_called_once_with("system_status", {}, brain.confirm)


if __name__ == "__main__":
    unittest.main()
