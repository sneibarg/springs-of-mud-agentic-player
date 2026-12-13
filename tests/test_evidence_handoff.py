import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.agent.Agent import Agent
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.runtime.RuntimeSession import _begin_play, _play_engine
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.rest.AuthResponse import AuthResponse
from som_agentic_player.net.rest.CharacterSummary import CharacterSummary
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from som_agentic_player.net.rest.KmClient import KmClient, KmError
from som_agentic_player.net.rest.KmPlayer import KmPlayer
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.evidence.HandoffPolicy import HandoffPolicy
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.knowledge.LevelGoal import LevelGoal
from som_agentic_player.channel.PlayError import PromptTimeout
from som_agentic_player.session.SessionBinding import SessionBinding
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from tests.test_gameplay_engine import _Clock, _QueueClient, _channel, _Km


class _Player:
    def __init__(self):
        self.name = "Player-account-Example"
        self.calls = []
        self.committed = []
        self.fail_at = None
        self.reasoning_at = None
        self.after = None

    def assert_expression(self, expression, *, timeout_s=None):
        self.calls.append((expression, timeout_s))
        self.committed.append(expression)
        if self.after is not None:
            self.after()
        if len(self.calls) == self.fail_at:
            raise KmError("timeout with unknown outcome")
        if len(self.calls) == self.reasoning_at:
            return KmAnswer(True, "nil", errors=("reasoning error",))
        return KmAnswer(True, "t")

    def query(self, expression, *, timeout_s=None):
        if expression.startswith("(write-kb "):
            return KmAnswer(True, "(t)", text=";;; Current state of the KB\n")
        return KmAnswer(True, "nil")


def _commands(memory, names):
    return memory.session.evidence.append("commands", origin="gameplay", payload={"available": names}, transferable=True)


def _bound():
    memory = WorkingMemory()
    character = CharacterSummary("character-id", "Example", 1)
    auth = AuthResponse("account-id", "", "", "account", "", [character])
    account = SimpleNamespace(auth=auth, character=character, logged_on=True, session=SimpleNamespace(client=_QueueClient()), connection=None, auth_base_url="http://game:9080", telnet_host="game", telnet_port=6969, auth_client=None)
    agent = Agent("agent-id", "Agent", "account", "Example")
    player = _Player()
    binding = SessionBinding(account, agent, player, memory)
    binding.prepare()
    memory.session.last_prompt = "<30hp 10m 10mv>"
    binding.activate()
    return memory, account, agent, player, binding


class TestEvidenceHandoff(unittest.TestCase):
    def setUp(self):
        self.memory = WorkingMemory()
        self.player = _Player()
        self.clock = _Clock()
        self.valid = True
        self.handoff = EvidenceHandoff(self.memory, self.player, validate=self.guard, clock=self.clock)

    def guard(self):
        if not self.valid:
            raise KmError("identity changed")

    def test_partial_network_failure_resumes_identical_plan_without_losing_evidence(self):
        record = _commands(self.memory, ["look", "north"])
        expected = KmEvidenceAdapter(self.player.name).plan(record, self.memory.session.evidence).expressions
        self.player.fail_at = 2
        self.assertEqual(self.handoff.tick(reason="bootstrap").status, "failed")
        self.assertEqual(self.memory.session.handoff.next_expression[record.observation_id], 1)
        self.assertNotIn(record.observation_id, self.memory.session.evidence.accepted_ids)
        self.assertEqual(self.handoff.tick(reason="query").status, "backoff")
        self.assertEqual(len(self.player.calls), 2)
        self.clock.now += 5
        self.assertTrue(self.handoff.synchronize())
        self.assertEqual([call[0] for call in self.player.calls], [expected[0], expected[1], expected[1], expected[2]])
        self.assertEqual(set(self.player.committed), set(expected))
        self.assertIn(record.observation_id, self.memory.session.evidence.accepted_ids)

    def test_reasoning_errors_are_not_acknowledged_despite_http_success(self):
        record = _commands(self.memory, [])
        self.player.reasoning_at = 1
        self.assertEqual(self.handoff.tick(reason="shutdown").status, "failed")
        self.assertEqual(self.memory.session.evidence.accepted_ids, set())
        self.assertEqual(self.memory.session.handoff.next_expression.get(record.observation_id, 0), 0)

    def test_expression_and_observation_limits_continue_on_the_next_bounded_batch(self):
        self.handoff.policy = replace(self.handoff.policy, max_expressions=1, max_observations=1)
        first = _commands(self.memory, ["look"])
        second = _commands(self.memory, [])
        self.assertFalse(self.handoff.synchronize())
        self.assertEqual(len(self.player.calls), 1)
        self.assertNotIn(first.observation_id, self.memory.session.evidence.accepted_ids)
        self.assertFalse(self.handoff.synchronize())
        self.assertIn(first.observation_id, self.memory.session.evidence.accepted_ids)
        self.assertTrue(self.handoff.synchronize())
        self.assertEqual(len(self.player.calls), 3)
        self.assertIn(second.observation_id, self.memory.session.evidence.accepted_ids)

    def test_time_budget_bounds_calls_and_passes_remaining_request_timeout(self):
        self.handoff.policy = replace(self.handoff.policy, time_budget_s=1.0, request_timeout_s=0.5)
        _commands(self.memory, ["look", "north"])
        self.player.after = lambda: setattr(self.clock, "now", self.clock.now + 0.6)
        self.assertFalse(self.handoff.synchronize())
        self.assertEqual(len(self.player.calls), 2)
        self.assertEqual(self.player.calls[0][1], 0.5)
        self.assertAlmostEqual(self.player.calls[1][1], 0.4)

    def test_time_and_volume_trigger_periodic_handoff(self):
        _commands(self.memory, [])
        self.assertEqual(self.handoff.tick().status, "pending")
        self.assertEqual(self.player.calls, [])
        self.clock.now = 30
        self.assertEqual(self.handoff.tick().status, "synchronized")
        self.handoff.policy = replace(self.handoff.policy, pending_limit=2)
        _commands(self.memory, [])
        _commands(self.memory, [])
        self.assertEqual(self.handoff.tick().status, "synchronized")

    def test_unsupported_gap_does_not_hide_later_acceptance_or_advance_coverage(self):
        first = _commands(self.memory, [])
        gap = self.memory.session.evidence.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
        last = _commands(self.memory, ["look"])
        self.assertEqual(self.handoff.tick(reason="bootstrap").status, "blocked")
        self.assertEqual(self.memory.session.evidence.accepted_ids, {first.observation_id, last.observation_id})
        self.assertEqual(self.memory.session.handoff.accepted_through, first.sequence)
        held = list(self.player.calls)
        self.assertFalse(self.handoff.synchronize())
        self.assertEqual(self.player.calls, held)
        self.assertIn(gap.observation_id, self.memory.session.handoff.blocked)

    def test_large_all_blocked_backlog_does_not_run_empty_batches_on_each_tick(self):
        journal = self.memory.session.evidence
        for index in range(53):
            journal.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
        for batch in range(8):
            self.handoff.tick(reason="bootstrap")
        self.assertEqual(len(self.handoff.state.blocked), 53)
        accepted = set(journal.accepted_ids)
        with patch.object(self.handoff.adapter, "plan", wraps=self.handoff.adapter.plan) as planner, patch("som_agentic_player.evidence.EvidenceHandoff.logger") as log:
            for tick in range(250):
                self.clock.now += 0.25
                result = self.handoff.tick()
                self.assertEqual((result.status, result.expressions, result.accepted, result.pending), ("blocked", 0, 0, 0))
                self.assertEqual(len(journal.review.active_ids()), 53)
            planner.assert_not_called()
            log.info.assert_not_called()
        self.assertEqual(journal.accepted_ids, accepted)
        self.assertEqual(self.player.calls, [])
        self.assertFalse(self.handoff.synchronize())

    def test_blocked_backlog_does_not_count_toward_the_runnable_volume_trigger(self):
        journal = self.memory.session.evidence
        for index in range(53):
            record = journal.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
            self.handoff.state.blocked[record.observation_id] = "No KM mapping for players"
        self.handoff.policy = replace(self.handoff.policy, pending_limit=2)
        first = _commands(self.memory, ["look"])
        self.assertEqual(self.handoff.tick().status, "blocked")
        self.assertFalse(self.player.calls)
        second = _commands(self.memory, ["north"])
        result = self.handoff.tick()
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.accepted, 2)
        self.assertEqual(journal.accepted_ids, {first.observation_id, second.observation_id})
        self.assertEqual(self.handoff.state.accepted_through, 0)

    def test_small_new_work_behind_blocked_records_runs_when_the_interval_expires(self):
        journal = self.memory.session.evidence
        gap = journal.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
        self.handoff.tick(reason="bootstrap")
        new = _commands(self.memory, ["look"])
        self.assertEqual(self.handoff.tick().status, "blocked")
        self.assertFalse(self.player.calls)
        self.clock.now += self.handoff.policy.interval_s
        result = self.handoff.tick()
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.accepted, 1)
        self.assertIn(new.observation_id, journal.accepted_ids)
        self.assertNotIn(gap.observation_id, journal.accepted_ids)

    def test_partial_mapping_expressions_are_not_replayed_after_newer_indexes(self):
        partial = self.memory.session.evidence.append("score", origin="gameplay", payload={"room_updates": [], "beings": [], "visit": {"current": False}}, transferable=True)
        last = _commands(self.memory, ["look"])
        self.handoff.tick(reason="bootstrap")
        held = len(self.player.calls)
        self.assertIn(partial.observation_id, self.memory.session.handoff.blocked)
        self.assertIn(last.observation_id, self.memory.session.evidence.accepted_ids)
        self.handoff.tick(reason="idle")
        self.assertEqual(len(self.player.calls), held)

    def test_identity_change_before_or_during_write_prevents_acknowledgment(self):
        record = _commands(self.memory, [])
        self.valid = False
        self.assertEqual(self.handoff.tick(reason="shutdown").status, "identity_mismatch")
        self.assertEqual(self.player.calls, [])
        self.valid = True
        self.player.after = lambda: setattr(self, "valid", False)
        self.assertEqual(self.handoff.tick(reason="bootstrap").status, "failed")
        self.assertNotIn(record.observation_id, self.memory.session.evidence.accepted_ids)

    def test_clear_invalidates_coordinator_and_live_state_is_preserved_after_success(self):
        self.memory.session.room.observe("Temple", ["north"])
        _commands(self.memory, ["look"])
        room = self.memory.session.room.to_review()
        self.assertTrue(self.handoff.synchronize())
        self.assertEqual(self.memory.session.room.to_review(), room)
        self.memory.clear()
        self.assertEqual(self.handoff.tick(reason="shutdown").status, "identity_mismatch")

    def test_recreated_coordinator_keeps_receipts_and_local_review_round_trips(self):
        record = _commands(self.memory, ["look", "north"])
        self.player.fail_at = 2
        self.handoff.tick(reason="bootstrap")
        review = json.loads(json.dumps(self.memory.session.to_review()))
        self.assertEqual(PlaySession.from_json(review).to_review(), review)
        replacement = EvidenceHandoff(self.memory, self.player, validate=self.guard, clock=self.clock)
        self.assertTrue(replacement.synchronize())
        self.assertEqual(self.player.calls[1][0], self.player.calls[2][0])
        self.assertEqual(self.memory.session.handoff.next_expression[record.observation_id], 3)

    def test_wrong_player_and_changed_inflight_plan_are_rejected(self):
        record = _commands(self.memory, ["look"])
        self.player.fail_at = 2
        self.handoff.tick(reason="bootstrap")
        other = _Player()
        other.name = "Player-other-Example"
        with self.assertRaises(KmError):
            EvidenceHandoff(self.memory, other, validate=self.guard)
        self.memory.session.handoff.plan_hashes[record.observation_id] = "changed"
        self.clock.now += 5
        self.assertEqual(self.handoff.tick(reason="query").status, "failed")
        self.assertEqual(len(self.player.calls), 2)

    def test_bootstrap_marker_is_published_only_after_full_record_acceptance(self):
        record = _commands(self.memory, [])
        progress = self.memory.session.bootstrap
        progress.begin(self.player.name)
        progress.stages = {"commands": True}
        progress.require(record.observation_id)
        progress.finish_collection()
        self.handoff.tick(reason="bootstrap")
        self.assertEqual(progress.status, "complete")
        self.assertTrue(progress.marker_reset)
        self.assertTrue(self.player.calls[-2][0].endswith("(som-bootstrap (f)))"))
        self.assertTrue(self.player.calls[-1][0].endswith("(som-bootstrap (t)))"))

    def test_policy_validates_local_overrides_without_new_agent_fields(self):
        self.assertEqual(HandoffPolicy.from_json({"maxExpressions": 3}).max_expressions, 3)
        for value in (0, -1, True, float("nan")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                HandoffPolicy(time_budget_s=value)

    def test_failure_after_an_accepted_record_stops_later_writes_until_retry(self):
        first = _commands(self.memory, [])
        second = _commands(self.memory, ["look"])
        self.player.fail_at = 2
        self.handoff.tick(reason="bootstrap")
        self.assertEqual(self.memory.session.evidence.accepted_ids, {first.observation_id})
        self.assertEqual(self.memory.session.handoff.accepted_through, first.sequence)
        last = _commands(self.memory, [])
        self.clock.now += 5
        self.assertTrue(self.handoff.synchronize())
        self.assertIn(second.observation_id, self.memory.session.evidence.accepted_ids)
        self.assertIn(last.observation_id, self.memory.session.evidence.accepted_ids)
        self.assertEqual(self.player.calls[1][0], self.player.calls[2][0])
        self.assertIn("(som-known-command ((:seq)))", self.player.calls[-1][0])

    def test_completion_failure_retries_marker_without_resending_accepted_records(self):
        record = _commands(self.memory, [])
        progress = self.memory.session.bootstrap
        progress.begin(self.player.name)
        progress.stages = {"commands": True}
        progress.require(record.observation_id)
        progress.finish_collection()
        self.player.fail_at = 3
        self.assertEqual(self.handoff.tick(reason="bootstrap").status, "failed")
        self.assertEqual(progress.status, "awaiting_acceptance")
        self.assertIn(record.observation_id, self.memory.session.evidence.accepted_ids)
        self.clock.now += 5
        self.assertTrue(self.handoff.synchronize())
        self.assertEqual(progress.status, "complete")
        self.assertEqual(self.player.calls[2][0], self.player.calls[3][0])


class TestSessionBinding(unittest.TestCase):
    def test_binding_needs_prompt_and_reuses_identity_for_same_connection(self):
        memory, account, agent, player, binding = _bound()
        previous = memory.session.identity
        self.assertEqual(previous.session_id, memory.session.evidence.stream_id)
        replacement = SessionBinding(account, agent, player, memory)
        replacement.prepare()
        replacement.activate()
        self.assertIs(memory.session.identity, previous)
        memory.session.last_prompt = ""
        with self.assertRaises(KmError):
            replacement.activate()

    def test_reconnect_archives_pending_under_original_identity_and_starts_fresh(self):
        memory, account, agent, player, old = _bound()
        record = _commands(memory, ["look"])
        memory.session.observe_commands(["look"])
        original = memory.session
        account.session = SimpleNamespace(client=_QueueClient())
        replacement = SessionBinding(account, agent, player, memory)
        replacement.prepare()
        self.assertIs(memory.prior_sessions[0], original)
        self.assertEqual(original.evidence.pending(), [record])
        self.assertFalse(memory.session.commands_observed)
        self.assertEqual(memory.session.evidence.records, [])
        with self.assertRaises(KmError):
            old.guard()
        memory.session.last_prompt = "<30hp 10m 10mv>"
        replacement.activate()
        self.assertNotEqual(memory.session.identity.session_id, original.identity.session_id)

    def test_wrong_account_character_id_and_disabled_agent_prevent_binding(self):
        for change in ("account", "character", "disabled", "player", "missing"):
            memory, account, agent, player, _binding = _bound()
            if change == "account":
                account.auth.account_name = "other"
            elif change == "character":
                account.character = CharacterSummary("different-id", "Example")
            elif change == "disabled":
                agent.enabled = False
            elif change == "player":
                player.name = "Player-other-Example"
            else:
                account.auth.player_character_list = []
            with self.subTest(change=change), self.assertRaises(KmError):
                SessionBinding(account, agent, player, memory)

    def test_connection_and_auth_replacement_and_deployment_changes_invalidate_guard(self):
        for change in ("connection", "auth", "world", "disconnect"):
            memory, account, agent, player, binding = _bound()
            if change == "connection":
                account.session = SimpleNamespace(client=_QueueClient())
            elif change == "auth":
                account.auth = replace(account.auth)
            elif change == "world":
                account.telnet_port += 1
            else:
                account.session.client.connected = False
            with self.subTest(change=change), self.assertRaises(KmError):
                binding.guard()

    def test_serialization_excludes_runtime_auth_and_connection_and_cannot_restore_authority(self):
        memory, account, agent, player, binding = _bound()
        review = memory.session.to_review()
        self.assertNotIn("connection", review["identity"])
        self.assertNotIn("authentication", review["identity"])
        restored = PlaySession.from_json(json.loads(json.dumps(review)))
        self.assertIsNone(restored.identity.connection)
        memory.session = restored
        with self.assertRaises(KmError):
            binding.guard()


class TestHandoffLifecycle(unittest.TestCase):
    def test_idle_maintenance_and_transition_run_on_the_drive_thread_without_game_commands(self):
        control = PlayerControl(writer=lambda _text: None)
        reasons = []
        control.handle("play")

        def step():
            control.handle("idle")
            return False

        def maintain(reason):
            reasons.append(reason)
            if reason == "idle":
                control.stop()

        control.drive(lambda: None, on_step=step, on_maintenance=maintain, wait_s=0.001)
        self.assertIn("periodic", reasons)
        self.assertEqual(reasons[-1], "idle")
        idle = PlayerControl(writer=lambda _text: None)
        calls = []
        idle.drive(lambda: self.fail("idle started play"), on_maintenance=lambda reason: (calls.append(reason), idle.stop()), wait_s=0.001)
        self.assertEqual(calls, ["periodic"])

    def test_query_gate_blocks_inference_but_preserves_local_danger_response(self):
        memory = WorkingMemory()
        memory.observe_commands(["look", "score", "flee"])
        memory.session.room.observe("Temple", [])
        memory.session.note_score(1, 0, 100, 30, 30, "standing")
        client = _QueueClient()
        km = _Km()
        player = _Player()
        handoff = EvidenceHandoff(memory, player, validate=lambda: None)
        memory.session.evidence.append("players", origin="gameplay", payload={"players": []}, transferable=True)
        engine = GameplayEngine(_channel(client), memory, WorldKnowledge(), km, goal=LevelGoal(2, "steady", 0), handoff=handoff)
        self.assertEqual(engine.step(), "")
        self.assertEqual(km.questions, [])
        memory.session.combat.fighting = True
        memory.session.last_prompt = "<1hp 10m 10mv>"
        client.on_send["flee"] = ["You flee head over heels!", "<20hp 10m 10mv>"]
        self.assertEqual(engine.step(), "flee")
        self.assertEqual(km.questions, [])

    def test_engine_creation_performs_post_bootstrap_handoff(self):
        memory, account, agent, player, binding = _bound()
        record = _commands(memory, ["look"])
        config = SimpleNamespace(level_goal=None)
        with patch("som_agentic_player.runtime.RuntimeSession._km_client", return_value=None):
            engine = _play_engine(account, config, memory, WorldKnowledge(), player=binding, room_current=False, channel=_channel(account.session.client))
        self.assertIsNotNone(engine.handoff)
        self.assertIn(record.observation_id, memory.session.evidence.accepted_ids)

    def test_main_refuses_mismatched_login_before_bootstrap_or_restore(self):
        memory, account, agent, player, _binding = _bound()
        account.character = CharacterSummary("other", "Other")
        with patch("som_agentic_player.runtime.RuntimeSession.Bootstrapper") as load, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertIsNone(_begin_play(account, None, agent, None, memory, player))
        load.assert_not_called()
        self.assertEqual(player.calls, [])

    def test_graceful_runtime_shutdown_invokes_bounded_maintenance(self):
        from som_agentic_player.main import run_agent
        from unittest.mock import Mock

        memory, account, agent, player, binding = _bound()
        player.ensure = lambda: None
        account.close = lambda: None
        engine = Mock()
        control = Mock()
        control.mode = "idle"

        def drive(on_play, **kwargs):
            on_play()
            kwargs["on_maintenance"]("idle")
            raise KeyboardInterrupt

        control.drive.side_effect = drive
        config = SimpleNamespace(connections_path="unused", auth_base_url="http://game:9080", login_path="/login", telnet_host="game", telnet_port=6969, api_base_url="http://game:9080", control_host="127.0.0.1", control_port=12345, initial_bootstrap=False)
        with patch("som_agentic_player.runtime.RuntimeSession.load_registry", return_value=SimpleNamespace(require=lambda _name: agent)), patch("som_agentic_player.runtime.RuntimeSession.KmPlayer", return_value=player), patch("som_agentic_player.runtime.RuntimeSession._km_client"), patch("som_agentic_player.runtime.RuntimeSession.ConnectionCatalog.load"), patch("som_agentic_player.runtime.RuntimeSession.AccountSession", return_value=account), patch("som_agentic_player.runtime.RuntimeSession.WorkingMemory", return_value=memory), patch("som_agentic_player.runtime.RuntimeSession.PlayerControl", return_value=control), patch("som_agentic_player.main.ControlServer"), patch("som_agentic_player.runtime.RuntimeSession.GameplayOutput"), patch("som_agentic_player.runtime.RuntimeSession._begin_play", return_value=engine), redirect_stdout(io.StringIO()):
            self.assertEqual(run_agent(agent.name, config), 0)
        self.assertEqual([call.kwargs["reason"] for call in engine.maintain.call_args_list], ["idle", "shutdown"])
        self.assertEqual(account.session.client.sent, [])
        record = _commands(memory, [])
        control.drive.side_effect = lambda on_play, **kwargs: on_play()
        with patch("som_agentic_player.runtime.RuntimeSession.load_registry", return_value=SimpleNamespace(require=lambda _name: agent)), patch("som_agentic_player.runtime.RuntimeSession.KmPlayer", return_value=player), patch("som_agentic_player.runtime.RuntimeSession._km_client"), patch("som_agentic_player.runtime.RuntimeSession.ConnectionCatalog.load"), patch("som_agentic_player.runtime.RuntimeSession.AccountSession", return_value=account), patch("som_agentic_player.runtime.RuntimeSession.WorkingMemory", return_value=memory), patch("som_agentic_player.runtime.RuntimeSession.PlayerControl", return_value=control), patch("som_agentic_player.main.ControlServer"), patch("som_agentic_player.runtime.RuntimeSession.GameplayOutput"), patch("som_agentic_player.runtime.RuntimeSession._begin_play", side_effect=PromptTimeout("interrupted bootstrap")), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(run_agent(agent.name, config), 1)
        self.assertIn(record.observation_id, memory.session.evidence.accepted_ids)

    def test_player_route_timeout_override_is_scoped_to_each_request(self):
        calls = []

        def request(method, url, json, headers, timeout):
            calls.append(timeout)
            return SimpleNamespace(content=b"{}", status_code=200, json=lambda: {"ok": True, "answer": "t"})

        client = KmClient(request=request)
        player = KmPlayer(client, "account", "Example")
        player.assert_expression("(test)", timeout_s=0.25)
        player.query("(test)", timeout_s=0.5)
        player.query("(test)")
        self.assertEqual(calls, [0.25, 0.5, 120.0])
        for timeout in (0, -1, True, float("inf")):
            with self.subTest(timeout=timeout), self.assertRaises(KmError):
                player.assert_expression("(test)", timeout_s=timeout)


if __name__ == "__main__":
    unittest.main()
