import io
import threading
import unittest
from concurrent.futures import CancelledError
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import FrozenInstanceError
from types import SimpleNamespace
from unittest.mock import Mock, patch

from som_agentic_player import Agent, AgentRuntime, RuntimeOperationError
from som_agentic_player.net.local.RuntimeControl import RuntimeControl
from som_agentic_player.channel.PlayError import PlayError


MODULE = "som_agentic_player.runtime.RuntimeSession."


class TestAgentRuntime(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.config = SimpleNamespace(connections_path="unused", auth_base_url="http://auth", login_path="/login", telnet_host="game", telnet_port=6969, initial_bootstrap=False)
        self.agent = Agent("1", "Example", "account", "character")
        self.account = SimpleNamespace(auth=None, session=None, logged_on=False, character=None, close=Mock(), connect=Mock(return_value="Connected."), logon=Mock(return_value="Logged on."), list_characters=Mock(return_value="Available characters."))
        self.registry = self.stack.enter_context(patch(MODULE + "load_registry"))
        self.registry.return_value.require.return_value = self.agent
        self.player = self.stack.enter_context(patch(MODULE + "KmPlayer"))
        self.stack.enter_context(patch(MODULE + "_km_client"))
        self.stack.enter_context(patch(MODULE + "ConnectionCatalog.load"))
        self.stack.enter_context(patch(MODULE + "AccountSession", return_value=self.account))
        self.engine = Mock()
        self.engine.step.return_value = False
        self.begin = self.stack.enter_context(patch(MODULE + "_begin_play", return_value=self.engine))
        self.runtime = AgentRuntime("Example", self.config)
        self.addCleanup(self._stop)

    def _stop(self):
        self.runtime.request_stop()
        self.assertIsNotNone(self.runtime.join(3))

    def _start(self):
        self.runtime.start().result(timeout=3)

    def _logged_on(self):
        self.account.logged_on = True
        self.account.session = SimpleNamespace(client=SimpleNamespace(connected=True))
        self.account.auth = object()

    def test_start_is_nonblocking_idempotent_and_reports_readiness(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        self.registry.side_effect = lambda config: (entered.set(), release.wait(2), SimpleNamespace(require=lambda name: self.agent))[-1]
        ready = self.runtime.start()
        self.assertTrue(entered.wait(1))
        self.assertFalse(ready.done())
        self.assertIs(ready, self.runtime.start())
        self.assertEqual(self.runtime.status().state, "starting")
        self.assertIsNone(self.runtime.join(0.01))
        release.set()
        ready.result(timeout=3)
        self.assertEqual(self.runtime.status().state, "running")
        self.assertEqual(self.runtime.status().mode, "idle")
        self.begin.assert_not_called()

    def test_requests_are_serialized_on_worker_and_snapshots_are_detached(self):
        self._logged_on()
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        step_threads = []

        def step():
            step_threads.append(threading.get_ident())
            entered.set()
            self.assertTrue(release.wait(2))
            return False

        self.engine.step.side_effect = step
        self._start()
        self.assertEqual(self.runtime.play().result(timeout=2).message, "Play.")
        self.assertTrue(entered.wait(2))
        idle = self.runtime.idle()
        cancelled = self.runtime.connect("ignored")
        self.assertTrue(cancelled.cancel())
        self.assertFalse(idle.done())
        release.set()
        self.assertEqual(idle.result(timeout=2).message, "Idle.")
        self.assertEqual(self.runtime.status().mode, "idle")
        self.account.connect.assert_not_called()
        self.assertNotEqual(step_threads[0], threading.get_ident())
        review = self.runtime.memory_review().result(timeout=2)
        review["session"] = "changed by host"
        self.assertIsInstance(self.runtime.memory_review().result(timeout=2)["session"], dict)
        with self.assertRaises(FrozenInstanceError):
            self.runtime.status().mode = "play"

    def test_bootstrap_completes_on_worker_without_changing_idle_mode(self):
        self._logged_on()
        self._start()
        self.assertEqual(self.runtime.bootstrap().result(timeout=2).message, "Bootstrap.")
        self.assertTrue(self.begin.call_args.kwargs["force"])
        self.assertEqual(self.runtime.status().mode, "idle")
        self.engine.step.assert_not_called()

    def test_initial_bootstrap_is_part_of_readiness_and_startup_has_no_console_output(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        self.config.initial_bootstrap = True
        self._logged_on()

        def bootstrap(account, catalog, agent, begin, *, emit):
            emit("info", "Bootstrap in progress.")
            entered.set()
            release.wait(2)
            return bool(begin())

        with patch(MODULE + "_run_initial_bootstrap", side_effect=bootstrap):
            ready = self.runtime.start()
            self.assertTrue(entered.wait(1))
            self.assertFalse(ready.done())
            self.assertEqual(self.runtime.status().state, "starting")
            release.set()
            ready.result(timeout=2)
        self.assertFalse(self.begin.call_args.kwargs.get("force", False))
        self.assertEqual(self.runtime.status().mode, "idle")
        self.assertTrue(any(event.message == "Bootstrap in progress." for event in self.runtime.poll_events()))

    def test_control_socket_acknowledges_bootstrap_while_direct_api_waits_for_completion(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        self._logged_on()

        def bootstrap(*args, **kwargs):
            entered.set()
            release.wait(2)
            return self.engine

        self.begin.side_effect = bootstrap
        self._start()
        self.assertEqual(RuntimeControl(self.runtime).handle("bootstrap"), "Bootstrap.")
        self.assertTrue(entered.wait(1))
        direct = self.runtime.bootstrap()
        self.assertFalse(direct.done())
        release.set()
        self.assertEqual(direct.result(timeout=2).message, "Bootstrap.")

    def test_failed_initial_login_preserves_idle_runtime_for_operator_retry(self):
        self.config.initial_bootstrap = True
        with patch(MODULE + "_run_initial_bootstrap", return_value=False):
            self._start()
        self.assertEqual(self.runtime.status().state, "running")
        self.assertEqual(self.runtime.status().mode, "idle")
        self.assertFalse(self.runtime.status().logged_on)
        self.begin.assert_not_called()
        self.assertTrue(any("remains idle" in event.message for event in self.runtime.poll_events()))

    def test_reconnect_invalidates_engine_before_resuming(self):
        self._logged_on()
        self.account.connect.side_effect = lambda name, **kwargs: setattr(self.account, "auth", object()) or "Connected."
        self._start()
        self.runtime.play().result(timeout=2)
        self.runtime.connect("saved").result(timeout=2)
        self.assertEqual(self.runtime.status().mode, "idle")
        self.runtime.play().result(timeout=2)
        self.assertEqual(self.begin.call_count, 2)

    def test_startup_failure_propagates_and_settles_queued_requests(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def failed(config):
            entered.set()
            release.wait(2)
            raise LookupError("missing agent")

        self.registry.side_effect = failed
        ready = self.runtime.start()
        self.assertTrue(entered.wait(1))
        pending = self.runtime.play()
        release.set()
        with self.assertRaisesRegex(LookupError, "missing agent"):
            ready.result(timeout=2)
        result = self.runtime.join(2)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.error, "LookupError")
        with self.assertRaises(RuntimeError):
            pending.result(timeout=1)
        self.account.close.assert_not_called()
        with self.assertRaises(RuntimeError):
            self.runtime.start()

    def test_stop_during_startup_is_nonblocking_and_skips_bootstrap(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        self.config.initial_bootstrap = True
        self.registry.side_effect = lambda config: (entered.set(), release.wait(2), SimpleNamespace(require=lambda name: self.agent))[-1]
        ready = self.runtime.start()
        self.assertTrue(entered.wait(1))
        pending = self.runtime.play()
        self.runtime.request_stop()
        self.assertEqual(self.runtime.status().state, "stopping")
        self.assertIsNone(self.runtime.join(0))
        release.set()
        self.assertEqual(self.runtime.join(2).exit_code, 0)
        with self.assertRaises(CancelledError):
            ready.result()
        with self.assertRaises(RuntimeError):
            pending.result()
        self.begin.assert_not_called()
        self.account.close.assert_called_once()

    def test_invalid_requests_and_stop_before_start_have_no_side_effects(self):
        with self.assertRaises(RuntimeOperationError):
            self.runtime.submit("dance").result()
        with self.assertRaises(RuntimeError):
            self.runtime.play().result()
        self.runtime.request_stop()
        self.runtime.request_stop()
        self.assertEqual(self.runtime.join().exit_code, 0)
        with self.assertRaises(RuntimeError):
            self.runtime.start()
        self.registry.assert_not_called()

    def test_manual_handoff_is_unavailable_for_runtime_owned_sessions(self):
        self._start()
        from som_agentic_player import HostSessionBusy
        with self.assertRaises(RuntimeOperationError):
            self.runtime.manual().result(timeout=2)
        self.assertEqual(self.runtime.status().state, "running")

    def test_step_failure_reports_error_and_always_closes_owned_resources(self):
        self._logged_on()
        self.engine.step.side_effect = PlayError("lost prompt")
        self._start()
        self.runtime.play().result(timeout=2)
        self.assertEqual(self.runtime.join(2).exit_code, 1)
        self.engine.maintain.assert_any_call(reason="shutdown")
        self.account.close.assert_called_once()
        self.assertEqual(self.runtime.status().state, "failed")
        self.assertTrue(any(event.kind == "error" for event in self.runtime.poll_events()))
        self.assertIsInstance(self.runtime.memory_review().result(timeout=1), dict)

    def test_shutdown_failure_is_reported_and_final_review_remains_detached(self):
        self.account.close.side_effect = OSError("close failed")
        self._start()
        self.runtime.request_stop()
        result = self.runtime.join(2)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.cleanup_errors, ("account: OSError",))
        self.assertEqual(self.runtime.status().state, "failed")
        review = self.runtime.memory_review().result(timeout=1)
        review["session"] = None
        self.assertIsInstance(self.runtime.memory_review().result(timeout=1)["session"], dict)

    def test_request_queue_is_bounded_and_cancelled_requests_are_not_executed(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        self.registry.side_effect = lambda config: (entered.set(), release.wait(2), SimpleNamespace(require=lambda name: self.agent))[-1]
        self.runtime.start()
        self.assertTrue(entered.wait(1))
        requests = [self.runtime.idle() for _ in range(128)]
        with self.assertRaisesRegex(RuntimeError, "queue is full"):
            self.runtime.idle().result()
        for request in requests:
            request.cancel()
        self.runtime.request_stop()
        release.set()
        self.assertEqual(self.runtime.join(2).exit_code, 0)
        self.assertTrue(all(request.cancelled() for request in requests))

    def test_thread_start_failure_returns_a_completed_failure(self):
        with patch("som_agentic_player.runtime.AgentRuntime.threading.Thread.start", side_effect=RuntimeError("cannot start thread")):
            with self.assertRaisesRegex(RuntimeError, "cannot start thread"):
                self.runtime.start().result(timeout=1)
        self.assertEqual(self.runtime.join(0).exit_code, 1)
        self.assertEqual(self.runtime.status().state, "failed")
        self.registry.assert_not_called()

    def test_worker_exit_during_request_settles_inflight_future_and_cleans_up(self):
        self._logged_on()
        self.begin.side_effect = SystemExit("unexpected dependency exit")
        self._start()
        with self.assertRaises(RuntimeOperationError):
            self.runtime.bootstrap().result(timeout=2)
        self.assertEqual(self.runtime.join(2).exit_code, 1)
        self.account.close.assert_called_once()

    def test_partial_startup_failure_closes_output_and_account_without_checkpoint_write(self):
        self.config.checkpoint_directory = "unused"
        with patch(MODULE + "CheckpointStore") as store, patch(MODULE + "GameplayOutput") as output:
            store.return_value.load.side_effect = ValueError("corrupt checkpoint")
            with self.assertRaisesRegex(ValueError, "corrupt checkpoint"):
                self.runtime.start().result(timeout=2)
            self.assertEqual(self.runtime.join(2).exit_code, 1)
            self.account.close.assert_called_once()
            output.return_value.close.assert_called_once()
            store.return_value.save.assert_not_called()

    def test_event_buffer_is_bounded_redacted_and_tracks_drops(self):
        for number in range(1030):
            self.runtime._emit("gameplay", str(number))
        self.runtime._emit("gameplay", 'logon {"accountId":"secret"}')
        self.runtime._emit("error", "Authorization: Bearer secret")
        events = self.runtime.poll_events(1024)
        self.assertEqual(len(events), 1024)
        self.assertEqual(events[0].sequence, 7)
        self.assertEqual(self.runtime.status().dropped_events, 6)
        self.assertEqual(self.runtime.poll_events(), [])
        with self.assertRaises(ValueError):
            self.runtime.poll_events(0)

    def test_embedded_operations_do_not_print_or_start_a_control_socket(self):
        self.account.auth = SimpleNamespace(account_name="account", player_character_list=[])
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("som_agentic_player.main.ControlServer", side_effect=AssertionError("listener opened")), redirect_stdout(stdout), redirect_stderr(stderr):
            self._start()
            self.assertEqual(RuntimeControl(self.runtime).handle("list"), "Available characters.")
            self._stop()
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(RuntimeControl(self.runtime).handle("list"), "Agent runtime is unavailable.")


if __name__ == "__main__":
    unittest.main()
