import os
import sys
import unittest
from dataclasses import replace
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.agent.AgentConfig import AgentConfig
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.control.RuntimeOperationError import RuntimeOperationError
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.runtime.RuntimeSession import RuntimeSession
from tests.test_evidence_handoff import _Player, _commands
from tests.test_gameplay_engine import _Clock, _QueueClient, _channel
from tests.test_session_evidence import _bootstrap


class TestBootstrapOutcomes(unittest.TestCase):
    def test_bounded_continuations_drain_small_backlogs_without_interval_sleeps(self):
        memory = WorkingMemory()
        clock = _Clock()
        handoff = EvidenceHandoff(memory, _Player(), validate=lambda: None, clock=clock)
        handoff.policy = replace(handoff.policy, max_observations=1)
        records = [_commands(memory, [name]) for name in ("look", "north", "save")]
        self.assertEqual(handoff.tick(reason="bootstrap").accepted, 1)
        self.assertEqual(handoff.tick().accepted, 1)
        self.assertEqual(handoff.tick().status, "synchronized")
        self.assertEqual(clock.now, 0)
        self.assertEqual(memory.session.evidence.accepted_ids, {record.observation_id for record in records})
        new = _commands(memory, ["score"])
        self.assertEqual(handoff.tick().status, "pending")
        self.assertNotIn(new.observation_id, memory.session.evidence.accepted_ids)
        clock.now += handoff.policy.interval_s
        self.assertEqual(handoff.tick().status, "synchronized")

    def test_required_unsupported_evidence_gives_a_persistent_actionable_blocked_status(self):
        memory = WorkingMemory()
        player = _Player()
        command = _commands(memory, ["look"])
        roster = memory.session.evidence.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
        progress = memory.session.bootstrap
        progress.begin(player.name)
        progress.stages = {"commands": True, "who": True}
        progress.require(command.observation_id)
        progress.require(roster.observation_id)
        progress.finish_collection()
        handoff = EvidenceHandoff(memory, player, validate=lambda: None)
        self.assertEqual(handoff.tick(reason="bootstrap").status, "blocked")
        self.assertEqual(progress.status, "blocked")
        self.assertIn("No KM mapping for players", progress.error)
        self.assertIn(roster.observation_id, progress.error)
        self.assertFalse(any("(som-bootstrap (t))" in expression for expression, timeout in player.calls))
        restored = PlaySession.from_json(memory.session.to_review())
        self.assertEqual(restored.bootstrap.status, "blocked")
        self.assertEqual(restored.bootstrap.error, progress.error)
        progress.update_handoff(memory.session.evidence, {})
        self.assertEqual(progress.status, "blocked")
        memory.session.evidence.review.reasons.pop(roster.observation_id)
        progress.update_handoff(memory.session.evidence, {})
        self.assertEqual(progress.status, "awaiting_acceptance")
        self.assertFalse(progress.ready(memory.session.evidence))

    def test_unrelated_blocked_records_do_not_prevent_a_ready_completion_marker(self):
        memory = WorkingMemory()
        player = _Player()
        required = _commands(memory, ["look"])
        memory.session.evidence.append("players", origin="gameplay", payload={"players": []}, transferable=True)
        handoff = EvidenceHandoff(memory, player, validate=lambda: None)
        handoff.tick(reason="bootstrap")
        progress = memory.session.bootstrap
        progress.begin(player.name)
        progress.stages = {"commands": True}
        progress.require(required.observation_id)
        progress.finish_collection()
        self.assertEqual(handoff.tick(reason="bootstrap").status, "blocked")
        self.assertEqual(progress.status, "complete")
        self.assertIn("(som-bootstrap (t))", player.calls[-1][0])

    def test_incomplete_look_reports_the_missing_stage_and_refuses_play_without_losing_evidence(self):
        bootstrap, client = _bootstrap(replies={"look": ["By the Temple Altar", "A quiet temple."]})
        bootstrap.bootstrap()
        progress = bootstrap.memory.session.bootstrap
        self.assertEqual(progress.status, "incomplete")
        self.assertIn("look", progress.error)
        previous = bootstrap.memory.session.evidence.to_review()
        session = RuntimeSession("Agent", AgentConfig("http://auth", "/login"), lambda kind, message: None)
        session.memory = bootstrap.memory
        session.account = SimpleNamespace(logged_on=True, character=SimpleNamespace(name="Example"), auth=SimpleNamespace(account_name="account"))
        session.agent = SimpleNamespace(account_name="account", character_name="Example")
        session.engine = SimpleNamespace()
        session.control = PlayerControl(memory=session.memory, account=session.account)
        with self.assertRaises(RuntimeOperationError) as caught:
            session.invoke("play")
        self.assertEqual(caught.exception.code, "bootstrap_incomplete")
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(session.control.mode, "idle")
        self.assertEqual(session.memory.session.evidence.to_review(), previous)

    def test_maintenance_reports_a_new_blocked_status_once_without_a_rebootstrap_loop(self):
        events = []
        session = RuntimeSession("Agent", AgentConfig("http://auth", "/login"), lambda kind, message: events.append((kind, message)))
        memory = WorkingMemory()
        session.memory = memory
        session.control = PlayerControl(memory=memory)
        player = _Player()
        required = memory.session.evidence.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
        progress = memory.session.bootstrap
        progress.begin(player.name)
        progress.stages = {"who": True}
        progress.require(required.observation_id)
        progress.finish_collection()
        client = _QueueClient()
        handoff = EvidenceHandoff(memory, player, validate=lambda: None)
        session.engine = GameplayEngine(_channel(client), memory, WorldKnowledge(), None, handoff=handoff)
        session.maintain("bootstrap")
        for tick in range(100):
            session.maintain("periodic")
        errors = [message for kind, message in events if kind == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("Bootstrap blocked", errors[0])
        self.assertIn("No KM mapping for players", errors[0])
        self.assertEqual(client.sent, [])
        self.assertFalse(memory.session.evidence.accepted_ids)
