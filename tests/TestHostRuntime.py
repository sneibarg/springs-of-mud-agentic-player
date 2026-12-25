import threading
import tempfile
import unittest
import json
from contextlib import ExitStack
from dataclasses import replace
from unittest.mock import Mock, patch

from som_agentic_player import Agent, AgentConfig, AgentRegistry, AgentRuntime, AuthenticatedContext, HostSession, HostSessionBusy, RuntimeOperationError
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.net.rest.KmSaveResult import KmSaveResult
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from tests.TestSituationKnowledge import SITUATION_TEXT
from tests.test_evidence_handoff import _Player
from som_agentic_player.control.EvidenceReviewControl import EvidenceReviewControl
from som_agentic_player.control.WorldKnowledgeControl import WorldKnowledgeControl
from som_agentic_player.memory.ProvisionState import ProvisionState
from som_agentic_player.net.local.RuntimeControl import RuntimeControl


MODULE = "som_agentic_player.runtime.RuntimeSession."
PROMPT = "<30hp 100m 100mv>"


class TestHostRuntime(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.runtimes = []
        self.addCleanup(self._stop)
        self.config = AgentConfig("http://game:9080", "/login", telnet_host="game", telnet_port=6969, defer_bootstrap=True)
        self.agent = Agent("agent-id", "Agent", "account", "Example")
        self.context = AuthenticatedContext.from_json({"id": "account-id", "accountName": "account", "playerCharacterList": [{"id": "character-id", "name": "Example"}, {"id": "other-id", "name": "Other"}]}, auth_base_url=self.config.auth_base_url, jwt_token="private-token")
        self.sent = []
        self.room_name = "The Temple of Mota"
        self.hold = set()
        self.entered = threading.Event()
        self.close = Mock()
        self.host = HostSession(self.context, "Example", telnet_host="game", telnet_port=6969, send_line=self._server, close=self.close)
        self.host.feed_line(PROMPT)
        self.player = _Player()
        self.player.ensure = Mock()
        self.player.save = Mock(return_value=KmSaveResult(True, "*" + self.player.name, "/server/player.km"))
        self.stack.enter_context(patch(MODULE + "load_registry", return_value=AgentRegistry([self.agent])))
        self.stack.enter_context(patch(MODULE + "KmPlayer", return_value=self.player))
        self.stack.enter_context(patch(MODULE + "_km_client", return_value=None))
        self.stack.enter_context(patch(MODULE + "_load_prompts", return_value={}))
        self.owned_sessions = self.stack.enter_context(patch(MODULE + "PlayerSession", side_effect=AssertionError("a second game connection was opened")))
        self.auth_posts = self.stack.enter_context(patch("som_agentic_player.net.rest.AuthClient._default_post", side_effect=AssertionError("a second login was requested")))
        self.catalog = self.stack.enter_context(patch(MODULE + "ConnectionCatalog.load", side_effect=AssertionError("saved credentials were read")))

    def _stop(self):
        for runtime in self.runtimes:
            runtime.request_stop()
            self.assertIsNotNone(runtime.join(3))

    def _runtime(self, *, host=None, config=None):
        runtime = AgentRuntime("Agent", config or self.config, host_session=host or self.host)
        self.runtimes.append(runtime)
        return runtime

    def _server(self, command):
        self.sent.append(command)
        if command in self.hold:
            self.entered.set()
            return
        replies = {"commands": ["look          help          areas         who           north"], "areas": [f"{'[1-5] Romy: Temple of Mota':<39}"], "who": ["[1    human    Mag] Example the agent", "Players found: 1"], "look": [self.room_name, "A quiet room.", "Obvious exits:", "North"]}
        lines = [command[5:].upper(), "A help description."] if command.startswith("help ") else replies.get(command, [])
        for line in [*lines, PROMPT]:
            self.host.feed_line(line)

    def _bootstrapped(self):
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        runtime.bootstrap().result(timeout=3)
        return runtime

    def test_wk_navigation_runs_on_worker_and_reads_current_stored_snapshot(self):
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        self.assertEqual(json.loads(runtime.submit("wk").result(timeout=2).message)["status"], "unavailable")
        self.player.query = Mock(return_value=KmAnswer(True, "(t)", text=SITUATION_TEXT))
        runtime.bootstrap("areas").result(timeout=3)
        self.player.query.side_effect = AssertionError("wk queried KM")
        sent = list(self.sent)
        calls = list(self.player.calls)
        threads = []
        original = WorldKnowledgeControl.handle

        def handle(control, argument):
            threads.append(threading.current_thread())
            return original(control, argument)

        with patch.object(WorldKnowledgeControl, "handle", autospec=True, side_effect=handle):
            summary = json.loads(runtime.submit("wk").result(timeout=2).message)
            self.assertEqual(summary["frames"], 8)
            frame = json.loads(runtime.submit("wk frame *Unknown").result(timeout=2).message)
            self.assertEqual(frame["items"][2]["facet"], "own_definition")
            followed = json.loads(runtime.submit("wk follow 0 1 0.1").result(timeout=2).message)
            self.assertEqual(followed["reference"], "*Look")
        self.assertEqual(len(threads), 3)
        self.assertTrue(all(thread is threads[0] for thread in threads))
        self.assertIsNot(threads[0], threading.current_thread())
        self.assertEqual(runtime.status().mode, "idle")
        self.assertEqual(self.sent, sent)
        self.assertEqual(self.player.calls, calls)
        self.player.query.side_effect = None

    def test_provision_requests_run_on_worker_and_preserve_idle_mode(self):
        runtime = self._bootstrapped()
        before = list(self.sent)
        threads = []
        original = ProvisionState.request

        def request(state, kind):
            threads.append(threading.current_thread())
            return original(state, kind)

        with patch.object(ProvisionState, "request", autospec=True, side_effect=request):
            result = runtime.provisions("food").result(timeout=2)
            self.assertEqual(result.operation, "provisions")
            self.assertEqual(dict(result.data["provisions"]), {"type": "food", "status": "seeking", "reason": ""})
            self.assertEqual(runtime.provisions().result(timeout=2).message, "Provisions food: seeking.")
            self.assertEqual(RuntimeControl(runtime).handle("provisions drink"), "Provisions drink: seeking.")
            self.assertEqual(runtime.provisions("off").result(timeout=2).message, "Provision search off.")
        self.assertEqual(len(threads), 3)
        self.assertTrue(all(thread is threads[0] for thread in threads))
        self.assertIsNot(threads[0], threading.current_thread())
        self.assertEqual(runtime.status().mode, "idle")
        self.assertEqual(self.sent, before)
        review = runtime.memory_review().result(timeout=2)["session"]["provisions"]
        self.assertEqual(review["request_status"], "idle")
        self.assertIsNone(review["hungry"])
        self.assertIsNone(review["thirsty"])

    def test_provision_request_before_first_bootstrap_survives_activation(self):
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        runtime.provisions("food").result(timeout=2)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.host.status().owner, "manual")
        runtime.bootstrap().result(timeout=3)
        review = runtime.memory_review().result(timeout=2)["session"]["provisions"]
        self.assertEqual((review["requested_type"], review["request_status"]), ("food", "seeking"))
        self.assertEqual(runtime.status().mode, "idle")

    def test_selective_bootstrap_runs_through_worker_and_preserves_full_progress(self):
        runtime = self._bootstrapped()
        before = runtime.memory_review().result(timeout=2)
        expected = {"commands": ["commands", "help look", "help help", "help areas", "help who", "help north"], "categories": ["help"], "help": ["help look", "help help", "help areas", "help who", "help north"], "areas": ["areas"], "who": ["who"], "look": ["look"], "items": ["look"], "exits": ["look"], "mobs": ["look"]}
        marker_calls = [expression for expression, timeout in self.player.calls if "som-bootstrap" in expression]
        for branch, commands in expected.items():
            with self.subTest(branch=branch):
                self.sent.clear()
                result = runtime.bootstrap(branch).result(timeout=3)
                self.assertEqual(result.operation, "bootstrap")
                self.assertEqual(self.sent, [""] + commands)
                self.assertEqual(runtime.status().mode, "idle")
                after = runtime.memory_review().result(timeout=2)
                self.assertEqual(after["session"]["bootstrap"], before["session"]["bootstrap"])
                self.assertEqual(after["session"]["available_commands"], before["session"]["available_commands"])
        self.assertEqual([expression for expression, timeout in self.player.calls if "som-bootstrap" in expression], marker_calls)

    def test_first_selective_bootstrap_does_not_skip_full_bootstrap_on_play(self):
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        runtime.submit("bootstrap areas").result(timeout=3)
        self.assertEqual(self.sent, ["areas"])
        self.assertEqual(runtime.memory_review().result(timeout=2)["session"]["bootstrap"]["status"], "not_started")
        self.sent.clear()
        runtime.play().result(timeout=3)
        runtime.idle().result(timeout=2)
        self.assertIn("commands", self.sent)
        self.assertIn("who", self.sent)
        self.assertIn("look", self.sent)
        self.assertEqual(runtime.memory_review().result(timeout=2)["session"]["bootstrap"]["status"], "complete")

    def test_completed_player_situation_loads_before_game_commands_and_skips_repeat_bootstrap(self):
        queries = []

        def query(expression, **kwargs):
            if expression.startswith("(write-kb "):
                self.assertEqual(self.sent, [])
                queries.append(expression)
                return KmAnswer(True, "(t)", text=SITUATION_TEXT)
            return KmAnswer(True, "nil")

        self.player.query = query
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        with patch("som_agentic_player.play.GameplayEngine.GameplayEngine.step", return_value=False):
            runtime.play().result(timeout=3)
            runtime.idle().result(timeout=2)
        self.assertEqual(self.sent, ["commands"])
        self.assertEqual(len(queries), 1)
        knowledge = runtime._session.engine.knowledge
        self.assertEqual(knowledge.commands.named("look").help_text, "Look around.")
        self.assertEqual(knowledge.area_named("Temple").author, "Romy")
        self.assertIn("*Unknown", knowledge.situation_frames)
        self.assertFalse(runtime._session.memory.session.room.current)
        self.assertTrue(runtime._session.memory.session.command_available("look"))
        self.assertFalse(any("som-bootstrap" in expression for expression, timeout in self.player.calls))

    def test_initial_bootstrap_configuration_reuses_completed_remote_situation(self):
        self.player.query = Mock(return_value=KmAnswer(True, "(t)", text=SITUATION_TEXT))
        runtime = self._runtime(config=replace(self.config, initial_bootstrap=True))
        runtime.start().result(timeout=3)
        self.assertEqual(self.sent, ["commands"])
        self.assertEqual(runtime.status().mode, "idle")
        self.assertEqual(len(runtime._session.engine.knowledge.situation_frames), 8)

    def test_new_login_lease_queries_again_and_reuses_completed_bootstrap(self):
        runtime = self._bootstrapped()
        old_context = runtime._session.engine.knowledge._situation_context
        runtime.manual().result(timeout=2)
        self.host.send_manual("look")
        self.sent.clear()
        queries = []

        def query(expression, **kwargs):
            if expression.startswith("(write-kb "):
                queries.append(expression)
                return KmAnswer(True, "(t)", text=SITUATION_TEXT)
            return KmAnswer(True, "nil")

        self.player.query = query
        with patch("som_agentic_player.play.GameplayEngine.GameplayEngine.step", return_value=False):
            runtime.play().result(timeout=3)
            runtime.idle().result(timeout=2)
        self.assertEqual(len(queries), 1)
        self.assertEqual(self.sent, ["commands"])
        self.assertIsNot(runtime._session.engine.knowledge._situation_context[0], old_context[0])
        self.assertIn("*Unknown", runtime._session.engine.knowledge.situation_frames)

    def test_uncompleted_remote_situation_does_not_skip_bootstrap(self):
        self.player.query = Mock(return_value=KmAnswer(True, "(t)", text=SITUATION_TEXT.replace("(som-bootstrap (t))", "(som-bootstrap (f))")))
        runtime = self._runtime(config=replace(self.config, initial_bootstrap=True))
        runtime.start().result(timeout=3)
        self.assertIn("help look", self.sent)
        self.assertIn("areas", self.sent)
        self.assertIn("who", self.sent)
        self.assertIn("look", self.sent)

    def test_explicit_bootstrap_refreshes_but_reads_assertions_only_once_per_connection(self):
        calls = []

        def query(expression, **kwargs):
            if expression.startswith("(write-kb "):
                calls.append(expression)
                return KmAnswer(True, "(t)", text=SITUATION_TEXT)
            return KmAnswer(True, "nil")

        self.player.query = query
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        runtime.bootstrap("areas").result(timeout=3)
        self.assertEqual(self.sent, ["areas"])
        self.sent.clear()
        runtime.bootstrap("commands").result(timeout=3)
        self.assertIn("help look", self.sent)
        self.assertEqual(len(calls), 1)
        self.assertIn("*Unknown", runtime._session.engine.knowledge.situation_frames)

    def test_failed_situation_read_is_retryable_and_does_not_bootstrap_or_fail_runtime(self):
        self.player.query = Mock(side_effect=KmError("query unavailable"))
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        with self.assertRaises(RuntimeOperationError) as caught:
            runtime.play().result(timeout=3)
        self.assertEqual(caught.exception.code, "knowledge_load_failed")
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(self.sent, [])
        self.assertEqual(runtime.status().state, "running")
        self.assertEqual(runtime.status().mode, "idle")
        self.player.query.side_effect = None
        self.player.query.return_value = KmAnswer(True, "(t)", text=SITUATION_TEXT)
        runtime.bootstrap("areas").result(timeout=3)
        self.assertEqual(self.sent, ["areas"])

    def test_evidence_commands_execute_on_the_runtime_worker_and_leave_mode_unchanged(self):
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        threads = []
        original = EvidenceReviewControl.handle

        def handle(control, argument):
            threads.append(threading.current_thread())
            return original(control, argument)

        with patch.object(EvidenceReviewControl, "handle", autospec=True, side_effect=handle):
            result = runtime.submit("evidence review").result(timeout=2)
            self.assertIn('"pending_review": 0', result.message)
            result = runtime.submit("evidence discard all").result(timeout=2)
            self.assertIn("No matching", result.message)
        self.assertEqual(len(threads), 2)
        self.assertIs(threads[0], threads[1])
        self.assertIsNot(threads[0], threading.current_thread())
        self.assertEqual(runtime.status().mode, "idle")

    def test_adopts_existing_login_without_connecting_or_logging_on_again(self):
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        self.assertEqual(runtime.status().command_owner, "manual")
        self.assertTrue(runtime.status().logged_on)
        self.assertEqual(runtime.connect().result(timeout=2).message, "Host session is already attached.")
        with self.assertRaises(RuntimeOperationError) as caught:
            runtime.logon("Other").result(timeout=2)
        self.assertEqual(caught.exception.code, "host_managed_login")
        with self.assertRaises(RuntimeOperationError):
            runtime.connect("saved").result(timeout=2)
        self.assertEqual(self.sent, [])
        self.owned_sessions.assert_not_called()
        self.auth_posts.assert_not_called()
        self.catalog.assert_not_called()

    def test_initial_bootstrap_refreshes_host_session_and_preserves_idle_mode(self):
        runtime = self._runtime(config=replace(self.config, initial_bootstrap=True))
        runtime.start().result(timeout=3)
        self.assertEqual(runtime.status().mode, "idle")
        self.assertEqual(runtime.status().command_owner, "runtime")
        review = runtime.memory_review().result(timeout=2)
        self.assertEqual(review["session"]["room"]["name"], self.room_name)
        self.assertIn("commands", self.sent)
        self.assertIn("look", self.sent)
        self.assertFalse(any(command.startswith("logon ") for command in self.sent))

    def test_bootstrap_events_are_structured_and_do_not_duplicate_the_host_transcript(self):
        runtime = self._bootstrapped()
        events = runtime.poll_events(1024)
        progress = [event for event in events if event.kind == "bootstrap_progress"]
        self.assertGreaterEqual(len(progress), 3)
        self.assertEqual(progress[0].data["bootstrap"]["status"], "collecting")
        self.assertTrue(progress[-1].data["bootstrap"]["stages"]["look"])
        self.assertFalse(any(event.kind == "gameplay" for event in events))
        self.assertNotIn("private-token", repr(events))
        with self.assertRaises(RuntimeOperationError) as caught:
            runtime.submit("output file unwanted.txt").result(timeout=2)
        self.assertEqual(caught.exception.code, "host_managed_transcript")

    def test_manual_handoff_invalidates_prior_binding_and_resume_refreshes_observations(self):
        runtime = self._bootstrapped()
        binding = runtime._session.engine.player
        old_client = runtime._session.account.session.client
        old_stream = runtime.memory_review().result(timeout=2)["session"]["evidence"]["stream_id"]
        self.assertEqual(runtime.manual().result(timeout=2).message, "Manual.")
        self.assertEqual(runtime.status().command_owner, "manual")
        self.assertFalse(old_client.connected)
        with self.assertRaises(KmError):
            binding.guard()
        self.assertFalse(runtime.memory_review().result(timeout=2)["session"]["room"]["current"])
        self.room_name = "The Northern Garden"
        self.host.send_manual("look")
        runtime.bootstrap().result(timeout=3)
        review = runtime.memory_review().result(timeout=2)
        self.assertEqual(review["session"]["room"]["name"], self.room_name)
        self.assertNotEqual(review["session"]["evidence"]["stream_id"], old_stream)
        self.assertFalse(old_client.connected)
        with self.assertRaises(KmError):
            binding.guard()

    def test_idle_retains_command_lease_until_explicit_manual_handoff(self):
        runtime = self._bootstrapped()
        runtime.play().result(timeout=2)
        runtime.idle().result(timeout=2)
        self.assertEqual(runtime.status().command_owner, "runtime")
        with self.assertRaises(HostSessionBusy):
            self.host.send_manual("look")
        runtime.manual().result(timeout=2)
        self.host.send_manual("look")

    def test_manual_handoff_waits_for_and_folds_inflight_response(self):
        runtime = self._bootstrapped()
        engine = runtime._session.engine
        self.hold.add("north")
        engine._choose = lambda: "north" if "north" not in self.sent else ""
        runtime.play().result(timeout=2)
        self.assertTrue(self.entered.wait(1))
        manual = runtime.manual()
        self.assertFalse(manual.done())
        with self.assertRaises(HostSessionBusy):
            self.host.send_manual("look")
        for line in ["The Northern Garden", "A quiet garden.", "Obvious exits:", "South", PROMPT]:
            self.host.feed_line(line)
        self.assertEqual(manual.result(timeout=2).message, "Manual.")
        review = runtime.memory_review().result(timeout=2)
        self.assertIsNone(review["session"]["pending_action"])
        self.assertEqual(self.sent.count("north"), 1)

    def test_incomplete_unsolicited_frame_refuses_handoff_without_failing_runtime(self):
        runtime = self._bootstrapped()
        self.host.feed_line("Marcus tells you 'Wait.'")
        with self.assertRaises(RuntimeOperationError):
            runtime.manual().result(timeout=2)
        self.assertEqual(runtime.status().state, "running")
        self.assertEqual(runtime.status().command_owner, "runtime")
        self.host.feed_line(PROMPT)
        self.assertEqual(runtime.manual().result(timeout=2).message, "Manual.")

    def test_takeover_waits_for_manual_command_completion_and_can_be_retried(self):
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        self.hold.add("look")
        self.host.send_manual("look")
        with self.assertRaises(RuntimeOperationError):
            runtime.play().result(timeout=2)
        self.assertEqual(runtime.status().state, "running")
        self.host.feed_line(PROMPT)
        self.hold.clear()
        runtime.bootstrap().result(timeout=3)
        self.assertEqual(runtime.status().command_owner, "runtime")

    def test_timeout_preserves_uncertain_action_and_does_not_close_borrowed_socket(self):
        runtime = self._bootstrapped()
        engine = runtime._session.engine
        engine.channel.timeout_s = 0.05
        engine.channel.poll_interval_s = 0.001
        engine._choose = lambda: "north"
        self.hold.add("north")
        runtime.play().result(timeout=2)
        self.assertEqual(runtime.join(2).exit_code, 1)
        self.assertEqual(self.host.status().owner, "blocked")
        self.assertFalse(self.host.status().attached)
        self.close.assert_not_called()
        self.assertEqual(runtime.memory_review().result(timeout=1)["session"]["pending_action"]["command"], "north")
        self.host.feed_line(PROMPT)
        self.host.recover_manual()
        self.assertEqual(self.sent.count("north"), 1)

    def test_disconnect_immediately_invalidates_binding_and_stops_runtime(self):
        runtime = self._bootstrapped()
        binding = runtime._session.engine.player
        self.host.disconnected()
        with self.assertRaises(KmError):
            binding.guard()
        self.assertIsNotNone(runtime.join(2))
        self.assertEqual(runtime.status().command_owner, "disconnected")
        self.close.assert_not_called()

    def test_one_runtime_cannot_steal_another_runtimes_session(self):
        first = self._runtime()
        first.start().result(timeout=2)
        second = self._runtime()
        with self.assertRaises(HostSessionBusy):
            second.start().result(timeout=2)
        self.assertEqual(second.join(2).exit_code, 1)
        self.assertTrue(self.host.status().attached)
        first.bootstrap().result(timeout=3)

    def test_close_policy_is_explicit_and_partial_startup_still_detaches(self):
        host = HostSession(self.context, "Example", telnet_host="game", telnet_port=6969, send_line=self._server, close=self.close, close_on_stop=True)
        runtime = self._runtime(host=host)
        runtime.start().result(timeout=2)
        runtime.request_stop()
        self.assertEqual(runtime.join(2).exit_code, 0)
        self.close.assert_called_once()
        self.assertFalse(host.connected)

    def test_partial_startup_failure_detaches_without_closing_borrowed_session(self):
        with tempfile.TemporaryDirectory() as directory, patch(MODULE + "CheckpointStore") as store:
            store.return_value.load.side_effect = ValueError("corrupt checkpoint")
            runtime = self._runtime(config=replace(self.config, checkpoint_directory=directory))
            with self.assertRaises(ValueError):
                runtime.start().result(timeout=2)
            runtime.join(2)
        self.assertFalse(self.host.status().attached)
        self.assertEqual(self.host.status().owner, "manual")
        self.assertTrue(self.host.connected)
        self.close.assert_not_called()

    def test_failed_owned_close_invalidates_status_and_is_not_repeated(self):
        self.close.side_effect = OSError("cannot close")
        host = HostSession(self.context, "Example", telnet_host="game", telnet_port=6969, send_line=self._server, close=self.close, close_on_stop=True)
        runtime = self._runtime(host=host)
        runtime.start().result(timeout=2)
        runtime.request_stop()
        self.assertEqual(runtime.join(2).exit_code, 1)
        self.assertFalse(runtime.status().logged_on)
        self.assertEqual(runtime.status().command_owner, "disconnected")
        self.close.assert_called_once()

    def test_identity_or_endpoint_mismatch_never_claims_or_closes_host_connection(self):
        for character, endpoint in (("Other", "game"), ("Example", "another-game")):
            with self.subTest(character=character, endpoint=endpoint):
                host = HostSession(self.context, character, telnet_host=endpoint, telnet_port=6969, send_line=self._server, close=self.close, close_on_stop=True)
                runtime = self._runtime(host=host)
                with self.assertRaises(ValueError):
                    runtime.start().result(timeout=2)
                runtime.join(2)
                self.assertFalse(host.status().attached)
                self.assertTrue(host.connected)
        self.close.assert_not_called()

    def test_conflicting_authentication_sources_are_rejected_before_startup(self):
        for kwargs in ({"authenticated_context": self.context}, {"credentials_provider": lambda account: "password"}):
            with self.subTest(source=tuple(kwargs)), self.assertRaises(ValueError):
                AgentRuntime("Agent", self.config, host_session=self.host, **kwargs)
        self.assertFalse(self.host.status().attached)

    def test_host_authentication_mismatch_cannot_claim_the_connection(self):
        for origin, account in (("http://another-auth", "account"), (self.config.auth_base_url, "another-account")):
            with self.subTest(origin=origin, account=account):
                context = AuthenticatedContext.from_json({"id": "account-id", "accountName": account, "playerCharacterList": [{"id": "character-id", "name": "Example"}]}, auth_base_url=origin)
                host = HostSession(context, "Example", telnet_host="game", telnet_port=6969, send_line=self._server)
                runtime = self._runtime(host=host)
                with self.assertRaises(ValueError):
                    runtime.start().result(timeout=2)
                runtime.join(2)
                self.assertFalse(host.status().attached)
                self.assertTrue(host.connected)


if __name__ == "__main__":
    unittest.main()
