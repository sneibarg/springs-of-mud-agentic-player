import tempfile
import threading
import unittest
from contextlib import ExitStack
from dataclasses import replace
from unittest.mock import Mock, patch

from som_agentic_player import Agent, AgentConfig, AgentRegistry, AgentRuntime, AuthenticatedContext, RuntimeOperationError, RuntimeOperationResult
from som_agentic_player.net.local.RuntimeControl import RuntimeControl
from som_agentic_player.net.rest.KmAnswer import KmAnswer


MODULE = "som_agentic_player.runtime.RuntimeSession."


class TestRuntimeOperations(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.config = AgentConfig("http://auth", "/login")
        self.context = AuthenticatedContext.from_json({"id": "account-id", "accountName": "account", "playerCharacterList": [{"id": "character-id", "name": "Example", "level": 3}]}, auth_base_url="http://auth", jwt_token="private-token")
        self.stack.enter_context(patch(MODULE + "load_registry", return_value=AgentRegistry([Agent("agent-id", "Agent", "account", "Example")])))
        player = self.stack.enter_context(patch(MODULE + "KmPlayer")).return_value
        player.name = "Player-account-Example"
        player.query.return_value = KmAnswer(True, "(t)", text=";;; Empty player situation\n")
        self.stack.enter_context(patch(MODULE + "_km_client"))
        session = Mock()
        session.client.connected = True
        self.stack.enter_context(patch(MODULE + "PlayerSession", return_value=session))
        self.engine = Mock()
        self.engine.step.return_value = False
        self.begin = self.stack.enter_context(patch(MODULE + "_begin_play", return_value=self.engine))
        self.runtime = AgentRuntime("Agent", self.config, authenticated_context=self.context)
        self.addCleanup(self._stop)

    def _stop(self):
        self.runtime.request_stop()
        self.assertIsNotNone(self.runtime.join(3))

    def _start(self):
        self.runtime.start().result(timeout=2)

    def test_results_have_structured_detached_character_and_status_data(self):
        self._start()
        future = self.runtime.submit("list")
        result = future.result(timeout=2)
        self.assertTrue(future.accepted)
        self.assertIsInstance(result, RuntimeOperationResult)
        self.assertEqual(result.request_id, future.request_id)
        self.assertEqual(result.operation, "list")
        self.assertEqual(result.state, "completed")
        self.assertEqual(result.data["characters"][0]["name"], "Example")
        self.assertEqual(result.data["status"]["mode"], "idle")
        with self.assertRaises(TypeError):
            result.data["characters"][0]["name"] = "Changed"
        document = result.to_json()
        self.assertEqual(RuntimeOperationResult.from_json(document), result)
        document["data"]["characters"][0]["name"] = "Changed"
        self.assertEqual(result.data["characters"][0]["name"], "Example")
        self.assertNotIn("private-token", repr(result))

    def test_accepted_request_has_not_completed_until_the_worker_finishes(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        self.begin.side_effect = lambda *args, **kwargs: (entered.set(), release.wait(2), self.engine)[-1]
        self._start()
        self.runtime.logon("Example").result(timeout=2)
        operation = self.runtime.bootstrap()
        self.assertTrue(entered.wait(1))
        self.assertTrue(operation.accepted)
        self.assertFalse(operation.done())
        waiting = self.runtime.idle()
        events = self.runtime.poll_events(1024)
        self.assertEqual([event.kind for event in events if event.request_id == operation.request_id], ["operation_accepted", "operation_started"])
        self.assertEqual([event.kind for event in events if event.request_id == waiting.request_id], ["operation_accepted"])
        release.set()
        operation.result(timeout=2)
        waiting.result(timeout=2)
        terminal = [event for event in self.runtime.poll_events(1024) if event.kind == "operation_completed"]
        self.assertEqual([event.request_id for event in terminal], [operation.request_id, waiting.request_id])
        with self.assertRaises(TypeError):
            terminal[-1].data["status"]["mode"] = "play"

    def test_typed_preconditions_are_nonfatal_and_do_not_require_parsing_messages(self):
        self._start()
        for operation, code in ((self.runtime.play, "not_logged_on"), (lambda: self.runtime.logon("Unknown"), "character_unavailable"), (lambda: self.runtime.connect("Unknown"), "connection_not_found"), (self.runtime.manual, "unsupported_operation")):
            future = operation()
            with self.assertRaises(RuntimeOperationError) as caught:
                future.result(timeout=2)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(caught.exception.request_id, future.request_id)
            self.assertEqual(caught.exception.operation, future.operation)
            self.assertTrue(future.accepted)
            self.assertEqual(self.runtime.status().state, "running")
        result = self.runtime.logon("Example").result(timeout=2)
        self.assertTrue(result.data["status"]["logged_on"])
        self.assertEqual(result.data["character_name"], "Example")

    def test_rejected_requests_have_safe_correlated_events(self):
        future = self.runtime.submit("Authorization: Bearer private-token")
        with self.assertRaises(RuntimeOperationError) as caught:
            future.result()
        self.assertFalse(future.accepted)
        self.assertEqual(caught.exception.code, "invalid_command")
        event = self.runtime.poll_events()[0]
        self.assertEqual(event.kind, "operation_rejected")
        self.assertEqual(event.request_id, future.request_id)
        self.assertEqual(event.code, "invalid_command")
        self.assertNotIn("private-token", repr(event))

    def test_cancelled_queue_entry_emits_one_terminal_event(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        self.begin.side_effect = lambda *args, **kwargs: (entered.set(), release.wait(2), self.engine)[-1]
        self._start()
        self.runtime.logon("Example").result(timeout=2)
        active = self.runtime.bootstrap()
        self.assertTrue(entered.wait(1))
        cancelled = self.runtime.idle()
        self.assertTrue(cancelled.cancel())
        release.set()
        active.result(timeout=2)
        self.runtime.submit("list").result(timeout=2)
        events = [event for event in self.runtime.poll_events(1024) if event.request_id == cancelled.request_id]
        self.assertEqual([event.kind for event in events], ["operation_accepted", "operation_cancelled"])

    def test_fatal_request_error_is_typed_and_sanitized(self):
        self.begin.side_effect = ValueError("private-token")
        self._start()
        self.runtime.logon("Example").result(timeout=2)
        operation = self.runtime.bootstrap()
        with self.assertRaises(RuntimeOperationError) as caught:
            operation.result(timeout=2)
        self.assertEqual(caught.exception.code, "execution_failed")
        self.assertNotIn("private-token", str(caught.exception))
        self.assertEqual(self.runtime.join(2).exit_code, 1)
        events = [event for event in self.runtime.poll_events(1024) if event.request_id == operation.request_id]
        self.assertEqual(events[-1].code, "execution_failed")
        self.assertNotIn("private-token", repr(events))

    def test_shutdown_result_retains_persistence_outcome_after_events_are_drained(self):
        with tempfile.TemporaryDirectory() as directory:
            self.runtime = AgentRuntime("Agent", replace(self.config, checkpoint_directory=directory), authenticated_context=self.context)
            self._start()
            self.runtime.idle().result(timeout=2)
            self.runtime.request_stop()
            result = self.runtime.join(2)
            self.assertEqual(result.exit_code, 0)
            self.assertTrue(result.persistence["checkpoint"]["enabled"])
            self.assertGreater(result.persistence["checkpoint"]["writes"], 0)
            self.assertEqual(result.persistence["km_export"]["status"], "never")
            self.assertTrue(any(event.kind == "persistence" for event in self.runtime.poll_events(1024)))
            with self.assertRaises(TypeError):
                result.persistence["checkpoint"]["enabled"] = False

    def test_socket_adapter_preserves_text_replies_from_structured_results(self):
        self._start()
        control = RuntimeControl(self.runtime)
        self.assertEqual(control.handle("list"), "Available characters:\n- Example")
        self.assertIn("not available", control.handle("logon Unknown"))
        self.assertEqual(self.runtime.status().state, "running")

    def test_checkpoint_startup_failure_is_distinct_from_disabled_storage(self):
        with tempfile.TemporaryDirectory() as directory, patch(MODULE + "CheckpointStore") as store:
            store.return_value.load.side_effect = ValueError("invalid checkpoint")
            self.runtime = AgentRuntime("Agent", replace(self.config, checkpoint_directory=directory), authenticated_context=self.context)
            with self.assertRaises(ValueError):
                self.runtime.start().result(timeout=2)
            result = self.runtime.join(2)
        self.assertEqual(result.exit_code, 1)
        self.assertTrue(result.persistence["checkpoint"]["enabled"])
        self.assertEqual(result.persistence["checkpoint"]["error"], "ValueError")
        self.assertEqual(result.persistence["checkpoint"]["writes"], 0)


if __name__ == "__main__":
    unittest.main()
