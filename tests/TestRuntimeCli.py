import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

from som_agentic_player.main import run_agent
from som_agentic_player.runtime.RuntimeEvent import RuntimeEvent
from som_agentic_player.runtime.RuntimeResult import RuntimeResult


class TestRuntimeCli(unittest.TestCase):
    def test_control_listener_can_be_disabled_in_configuration(self):
        runtime = Mock()
        result = RuntimeResult(0)
        runtime.join.side_effect = [None, result, result]
        runtime.poll_events.return_value = []
        with patch("som_agentic_player.main.AgentRuntime", return_value=runtime), patch("som_agentic_player.main.ControlServer") as server:
            config = SimpleNamespace(control_enabled=False)
            self.assertEqual(run_agent("Example", config), 0)
        server.assert_not_called()
        runtime.request_stop.assert_called_once()

    def test_cli_owns_listener_console_output_and_exit_code(self):
        runtime = Mock()
        result = RuntimeResult(0)
        runtime.join.side_effect = [None, result, result]
        runtime.status.return_value = SimpleNamespace(state="running")
        runtime.poll_events.side_effect = [[RuntimeEvent(1, "gameplay", "A room."), RuntimeEvent(2, "info", "Bootstrap finished.")], [], []]
        stdout = io.StringIO()
        with patch("som_agentic_player.main.AgentRuntime", return_value=runtime) as factory, patch("som_agentic_player.main.ControlServer") as server, redirect_stdout(stdout):
            config = SimpleNamespace(control_host="127.0.0.1", control_port=9711)
            self.assertEqual(run_agent("Example", config), 0)
        factory.assert_called_once_with("Example", config)
        runtime.start.assert_called_once()
        runtime.request_stop.assert_called_once()
        server.return_value.start.assert_called_once()
        server.return_value.stop.assert_called_once()
        self.assertIn("A room.", stdout.getvalue())
        self.assertIn("Bootstrap finished.", stdout.getvalue())

    def test_keyboard_interrupt_requests_stop_and_waits_for_cleanup(self):
        runtime = Mock()
        result = RuntimeResult(1, cleanup_errors=("checkpoint failed",))
        runtime.join.side_effect = [KeyboardInterrupt(), None, result, result]
        runtime.status.return_value = SimpleNamespace(state="running")
        runtime.poll_events.return_value = []
        with patch("som_agentic_player.main.AgentRuntime", return_value=runtime), patch("som_agentic_player.main.ControlServer") as server:
            self.assertEqual(run_agent("Example", SimpleNamespace(control_host="127.0.0.1", control_port=9711)), 1)
        runtime.request_stop.assert_called_once()
        server.return_value.stop.assert_called_once()
        self.assertEqual(runtime.join.call_count, 4)

    def test_startup_failure_prints_event_and_never_binds_control_port(self):
        runtime = Mock()
        runtime.join.return_value = RuntimeResult(1, "LookupError")
        runtime.status.return_value = SimpleNamespace(state="failed")
        runtime.poll_events.side_effect = [[RuntimeEvent(1, "error", "Agent runtime failed (LookupError).")], []]
        stderr = io.StringIO()
        with patch("som_agentic_player.main.AgentRuntime", return_value=runtime), patch("som_agentic_player.main.ControlServer") as server, redirect_stderr(stderr):
            self.assertEqual(run_agent("missing", object()), 1)
        server.assert_not_called()
        self.assertIn("LookupError", stderr.getvalue())
        runtime.request_stop.assert_called_once()

    def test_listener_failure_still_stops_and_joins_runtime(self):
        runtime = Mock()
        runtime.status.return_value = SimpleNamespace(state="running")
        runtime.poll_events.return_value = []
        runtime.join.return_value = RuntimeResult(0)
        with patch("som_agentic_player.main.AgentRuntime", return_value=runtime), patch("som_agentic_player.main.ControlServer") as server:
            server.return_value.start.side_effect = OSError("port unavailable")
            with self.assertRaisesRegex(OSError, "port unavailable"):
                run_agent("Example", SimpleNamespace(control_host="127.0.0.1", control_port=9711))
        runtime.request_stop.assert_called_once()
        runtime.join.assert_called_once_with(0.1)
        server.return_value.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
