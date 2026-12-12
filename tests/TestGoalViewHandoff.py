import os
import sys
import unittest
from dataclasses import replace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.km.KmSyntax import goal_view_frame, request_frame
from som_agentic_player.knowledge.KnowledgeQuestions import area
from som_agentic_player.knowledge.LevelQuestion import LevelQuestion
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.knowledge.LevelGoal import LevelGoal
from som_agentic_player.memory.PlayClock import PlayClock
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.play.GameplayEngine import GameplayEngine
from tests import TestSessionKeepalive as keepalive_tests
from tests.test_evidence_handoff import _Player, _commands
from tests.test_km_evidence_adapter import _room_record


class TestGoalViewHandoff(unittest.TestCase):
    def test_reading_views_name_the_owner_and_purpose_and_retain_observation_identity(self):
        keepalive, clock, client, memory = keepalive_tests.TestSessionKeepalive()._ready()
        journal = memory.session.evidence
        first = _room_record(journal)
        second = _room_record(journal)
        adapter = KmEvidenceAdapter("Player-sneibarg-Janky")
        names = []
        for record in (first, second):
            plan = adapter.plan(record, journal)
            forms = [form for form in plan.expressions if "(instance-of (Som-Goal-View))" in form]
            self.assertEqual(len(forms), 1)
            subject = forms[0].split()[0][1:]
            self.assertRegex(subject, r"^\*som-goal-view-Player-sneibarg-Janky-reading--[0-9a-f]{24}$")
            self.assertEqual(subject, goal_view_frame(adapter.player_name, "reading", record.observation_id))
            names.append(subject)
        self.assertNotEqual(*names)

    def test_goal_views_separate_players_purposes_and_full_identities(self):
        base = goal_view_frame("Player-a", "reading", "stream:1")
        self.assertEqual(base, goal_view_frame("*Player-a", "reading", "stream:1"))
        for player, purpose, identity in (("Player-b", "reading", "stream:1"), ("Player-a", "level", "stream:1"), ("Player-a", "reading", "stream:2"), ("Player-a", "reading", "other:1")):
            self.assertNotEqual(base, goal_view_frame(player, purpose, identity))
        for purpose in ("a b", "a_20b", "é", "e", ") (bad"):
            self.assertRegex(goal_view_frame("Player-a", purpose, "s:1"), r"^\*[A-Za-z0-9_-]+$")
        for player, purpose, identity in (("Global", "reading", "s:1"), ("Player-a", "", "s:1"), ("Player-a", "reading", "")):
            with self.assertRaises(ValueError):
                goal_view_frame(player, purpose, identity)

    def test_inference_goal_view_names_are_readable_and_queries_use_the_same_identity(self):
        request = InferenceRequest.create(player_name="Player-a", session_id="session")
        question = LevelQuestion(LevelGoal(target_level=2, risk="steady", minutes=0), PlayClock(), [], [], areas_known=False, flee_hp=20, request=request)
        forms = question.expressions()
        subject = request_frame(request, "View")
        self.assertTrue(subject.startswith("*som-goal-view-Player-a-level-View--"))
        self.assertIn(subject, next(form for form in forms if "(instance-of (Som-Goal-View))" in form))
        self.assertTrue(all(subject in form for form in forms[-4:]))
        for changed in (replace(request, request_id="other"), replace(request, session_id="other"), replace(request, player_name="Player-b")):
            self.assertNotEqual(subject, request_frame(changed, "View"))
        area_question = area(replace(request, kind="area"), 10)
        self.assertIn("*som-goal-view-Player-a-area-AreaView--", "\n".join(area_question.expressions()))

    def test_idle_polling_during_handoff_does_not_add_healer_views_or_restart_receipts(self):
        keepalive, clock, client, memory = keepalive_tests.TestSessionKeepalive()._ready()
        record = _commands(memory, [f"command{index}" for index in range(40)])
        player = _Player()
        player.after = lambda: setattr(clock, "now", clock.now + 6)
        handoff = EvidenceHandoff(memory, player, validate=lambda: None, clock=clock)
        handoff.policy = replace(handoff.policy, max_expressions=1)
        engine = GameplayEngine(keepalive.channel, memory, WorldKnowledge(), None, handoff=handoff)
        for attempt in range(50):
            client.pending.extend(["The healer utters the words 'judicandus dies'.", "You feel better!", "<188hp 115m 142mv>"])
            self.assertTrue(engine.observe())
            result = engine.maintain(reason="query")
            if result.status == "synchronized":
                break
        self.assertEqual(result.status, "synchronized")
        self.assertEqual(memory.session.evidence.accepted_ids, {record.observation_id})
        self.assertEqual(len(player.calls), 41)
        self.assertEqual(len({expression for expression, timeout in player.calls}), 41)
        self.assertFalse(any("Som-Goal-View" in expression for expression, timeout in player.calls))
        self.assertTrue(client.sent)
        self.assertFalse(memory.session.observation_lines)

    def test_fragmented_background_keeps_raw_sources_without_semantic_work(self):
        keepalive, clock, client, memory = keepalive_tests.TestSessionKeepalive()._ready()
        pipeline = keepalive.observations
        fragment = pipeline.feed(["The healer utters the word 'fido'."], "", origin="gameplay", complete=False)
        final = pipeline.feed([""], "", origin="gameplay", prompt="<188hp 115m 142mv>")
        self.assertEqual(final.source_ids, (fragment.observation_id,))
        self.assertFalse(final.transferable)
        self.assertEqual(final.kind, "server_response")
        self.assertFalse(memory.session.evidence.pending())
        self.assertFalse(memory.session.observation_lines)

    def test_unknown_combat_and_command_replies_remain_semantic_evidence(self):
        for lines, command, pending in ((["A distant bell tolls."], "", None), (["The healer utters the word 'fido'.", "A distant bell tolls."], "", None), (["You feel better!"], "cast heal", None), (["You feel better!"], "", PendingAction("cast heal")), (["The rat hits you."], "", None)):
            with self.subTest(lines=lines, command=command, pending=pending):
                keepalive, clock, client, memory = keepalive_tests.TestSessionKeepalive()._ready()
                memory.session.pending_action = pending
                record = keepalive.observations.receive(lines, command, origin="gameplay", prompt="<188hp 115m 142mv>")
                self.assertTrue(record.transferable)
