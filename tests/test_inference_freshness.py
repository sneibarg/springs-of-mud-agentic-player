import json
import os
import sys
import unittest
from dataclasses import asdict
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.memory.PlayClock import PlayClock
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.CombatState import CombatState
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.knowledge.AggressionQuestion import AggressionQuestion
from som_agentic_player.knowledge.InferenceCoordinator import InferenceCoordinator
from som_agentic_player.knowledge.InferenceResult import InferenceResult
from som_agentic_player.km.KmSyntax import request_frame
from som_agentic_player.knowledge.LevelGoal import LevelGoal
from som_agentic_player.knowledge.LevelQuestion import LevelQuestion, MobileReading
from som_agentic_player.knowledge.RegearQuestion import RegearQuestion
from som_agentic_player.knowledge.RouteQuestion import RouteQuestion
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from tests.test_gameplay_engine import _engine, _QueueClient, _Km, _Situation, _LOOK
from tests.test_evidence_handoff import _bound


class TestInferenceFreshness(unittest.TestCase):
    def setUp(self):
        self.memory = WorkingMemory()
        self.knowledge = WorldKnowledge()
        self.player = _Situation()
        self.goal = LevelGoal(3, "steady", 0)
        self.settings = {"goal": asdict(self.goal), "risk": "steady"}
        self.runner = InferenceCoordinator(self.memory, self.knowledge, inputs=lambda: self.settings, player=self.player)

    def question(self, request):
        return LevelQuestion(self.goal, self.memory.session.progress, [], [], areas_known=False, flee_hp=20, request=request)

    def test_identical_questions_use_distinct_names_but_each_question_is_deterministic(self):
        first = self.question(self.runner.begin())
        second = self.question(self.runner.begin())
        self.assertNotEqual(first.request.request_id, second.request.request_id)
        self.assertNotEqual(first.expressions(), second.expressions())
        self.assertEqual(first.expressions(), first.expressions())
        self.assertEqual(first.request.evidence_revision, second.request.evidence_revision)
        self.assertNotIn("*Goal ", "\n".join(second.expressions()))
        self.assertNotIn("*View)", "\n".join(second.expressions()))

    def test_question_copies_inputs_and_projects_empty_membership_explicitly(self):
        clock = PlayClock(level=1)
        combat = CombatState(hit=30, max_hit=30)
        exits = ["north"]
        question = LevelQuestion(self.goal, clock, [], exits, areas_known=True, flee_hp=20, combat=combat)
        before = question.expressions()
        clock.level = 2
        combat.hit = 1
        exits.clear()
        self.assertEqual(question.expressions(), before)
        self.assertIn("(som-reading ((:seq)))", "\n".join(before))

    def test_changed_score_room_map_commands_and_raw_evidence_invalidate_context(self):
        for change in ("score", "room", "map", "commands", "raw"):
            with self.subTest(change=change):
                request = self.runner.begin()
                if change == "score":
                    self.memory.session.note_score(2, 1, 300, 30, 40, "standing")
                elif change == "room":
                    self.memory.session.room.observe("Temple", ["north"])
                elif change == "map":
                    self.memory.observe_room("Temple", exits=["north"])
                elif change == "commands":
                    self.memory.observe_commands(["look"])
                else:
                    self.memory.session.evidence.append("server_response", origin="gameplay", lines=["New message."])
                self.assertFalse(self.runner.current(request))
                self.assertGreater(self.memory.session.inference.evidence_revision, request.evidence_revision)

    def test_goal_and_risk_revisions_invalidate_without_changing_observation_revision(self):
        request = self.runner.begin()
        self.settings["risk"] = "cautious"
        self.assertFalse(self.runner.current(request))
        self.assertEqual(self.memory.session.inference.evidence_revision, request.evidence_revision)
        self.assertGreater(self.memory.session.inference.goal_revision, request.goal_revision)

    def test_result_is_tagged_and_only_the_matching_current_result_can_be_applied(self):
        request = self.runner.begin()
        result = self.runner.evaluate(self.question(request))
        self.assertIs(result.request, request)
        self.assertEqual(InferenceResult.from_json(json.loads(json.dumps(asdict(result)))), result)
        applied = []
        self.assertTrue(self.runner.accept(result, lambda: applied.append("accepted")))
        self.assertTrue(self.runner.action_ready())
        self.assertFalse(self.runner.accept(result, lambda: applied.append("repeated")))
        newer = self.runner.begin()
        self.assertFalse(self.runner.accept(result, lambda: applied.append("stale")))
        self.assertEqual(self.memory.session.inference.status, "pending")
        latest = self.runner.evaluate(self.question(newer))
        self.assertEqual(applied, ["accepted"])
        self.runner.handoff = SimpleNamespace(guard=lambda: None, synchronize=lambda: False)
        with self.assertRaises(KmError):
            self.runner.begin()
        self.assertEqual(self.memory.session.inference.status, "blocked")
        self.assertFalse(self.runner.accept(latest, lambda: applied.append("blocked")))

    def test_new_observation_during_an_assertion_stops_remaining_queries(self):
        request = self.runner.begin()
        original = self.player.assert_expression

        def changed(expression):
            self.memory.session.note_score(2, 0, 500, 30, 30, "standing")
            return original(expression)

        self.player.assert_expression = changed
        with self.assertRaises(KmError):
            self.runner.evaluate(self.question(request))
        self.assertEqual(self.player.queries, [])
        self.assertEqual(self.memory.session.inference.status, "stale")

    def test_changed_goal_during_answer_rejects_result(self):
        request = self.runner.begin()
        original = self.player.query

        def changed(expression):
            self.settings["goal"] = {"target_level": 10}
            return original(expression)

        self.player.query = changed
        with self.assertRaises(KmError):
            self.runner.evaluate(self.question(request))
        self.assertEqual(len(self.player.queries), 1)

    def test_clear_during_answer_does_not_apply_feedback_to_replacement_session(self):
        request = self.runner.begin()
        original = self.player.query
        self.player.query = lambda expression: (self.memory.clear(), original(expression))[1]
        with self.assertRaises(KmError):
            self.runner.evaluate(self.question(request))
        self.assertEqual(self.memory.session.inference.status, "idle")

    def test_acceptance_lease_checks_inputs_again_before_action(self):
        request = self.runner.begin()
        result = self.runner.evaluate(self.question(request))
        self.assertTrue(self.runner.accept(result, lambda: setattr(self.memory.session.progress, "cooldown_steps", 3)))
        self.assertTrue(self.runner.action_ready())
        self.memory.session.room.observe("Elsewhere", [])
        self.assertFalse(self.runner.action_ready())

    def test_failed_attempt_is_not_reused_and_retry_gets_a_new_identity(self):
        request = self.runner.begin()
        self.player.assert_expression = lambda _expression: KmAnswer(True, "nil", errors=("reasoning failed",))
        with self.assertRaises(KmError):
            self.runner.evaluate(self.question(request))
        self.assertEqual(self.memory.session.inference.status, "failed")
        with self.assertRaises(KmError):
            self.runner.evaluate(self.question(request))
        self.assertNotEqual(self.runner.begin().request_id, request.request_id)

    def test_baseline_is_one_isolated_batch_and_cannot_consume_bound_player_knowledge(self):
        km = _Km()
        isolated = InferenceCoordinator(self.memory, self.knowledge, inputs=lambda: {}, km=km)
        request = isolated.begin()
        isolated.evaluate(self.question(request))
        self.assertEqual(len(km.questions), 1)
        memory, _account, _agent, _player, _binding = _bound()
        invalid = InferenceCoordinator(memory, self.knowledge, inputs=lambda: {}, km=km)
        with self.assertRaises(KmError):
            invalid.begin()
        self.assertEqual(len(km.questions), 1)

    def test_player_questions_never_fall_back_to_baseline(self):
        km = _Km()
        retained = InferenceCoordinator(self.memory, self.knowledge, inputs=lambda: {}, player=self.player, km=km)
        request = retained.begin()
        retained.evaluate(self.question(request))
        self.assertEqual(km.questions, [])
        self.assertEqual(len(self.player.queries), 4)
        self.assertTrue(all(request_frame(request, "View") in query for query in self.player.queries))

    def test_short_baseline_answers_are_rejected(self):
        km = _Km()
        km.baseline = lambda _expressions: [KmAnswer(True, "nil")]
        runner = InferenceCoordinator(self.memory, self.knowledge, inputs=lambda: {}, km=km)
        request = runner.begin()
        with self.assertRaises(KmError):
            runner.evaluate(self.question(request))

    def test_route_aggression_and_regear_requests_renew_all_request_roots(self):
        for kind, factory in (("route", lambda request: RouteQuestion("A", "B", request=request)), ("aggression", lambda request: AggressionQuestion("A", "B", request=request)), ("regear", lambda request: RegearQuestion(["ring1", "ring2"], request=request))):
            with self.subTest(kind=kind):
                first = factory(self.runner.begin(kind))
                second = factory(self.runner.begin(kind))
                self.assertNotEqual(first.expressions(), second.expressions())
                self.assertEqual(first.expressions(), first.expressions())
                self.assertIn(first.request.request_id.encode().hex(), "\n".join(first.expressions()))

    def test_wrong_request_kind_and_invalid_regear_input_are_rejected(self):
        with self.assertRaises(ValueError):
            RouteQuestion("A", "B", request=InferenceRequest.create("level"))
        for parameters in ({"reserve": -1}, {"risk": "unknown"}, {"limit": True}):
            with self.subTest(parameters=parameters), self.assertRaises(ValueError):
                RegearQuestion([], **parameters)
        with self.assertRaises(ValueError):
            RegearQuestion(["same", "same"])

    def test_review_round_trip_keeps_context_but_legacy_restore_starts_fresh(self):
        self.runner.begin()
        review = json.loads(json.dumps(self.memory.session.to_review()))
        self.assertEqual(PlaySession.from_json(review).to_review(), review)

    def test_engine_rejects_changed_goal_before_feedback_or_command(self):
        client = _QueueClient()
        player = _Situation('((:seq (:args survey "information / communication" save "")))')
        engine = _engine(client, None, player=player)
        engine._observe(list(_LOOK), "look")
        engine.memory.session.note_score(1, 0, 1000, 30, 30, "standing")
        original = player.query

        def changed(expression):
            engine.goal = LevelGoal(20, "bold", 0)
            return original(expression)

        player.query = changed
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])
        self.assertEqual(engine.memory.session.progress.cooldown_steps, 0)
        self.assertEqual(engine.memory.session.inference.status, "stale")

    def test_engine_checks_accepted_inputs_again_at_action_boundary(self):
        client = _QueueClient()
        player = _Situation('((:seq (:args survey "information / communication" save "")))')
        engine = _engine(client, None, player=player)
        engine._observe(list(_LOOK), "look")
        engine.memory.session.note_score(1, 0, 1000, 30, 30, "standing")
        original = engine._accepted

        def changed(command):
            accepted = original(command)
            engine.memory.session.note_score(2, 0, 500, 30, 30, "standing")
            return accepted

        engine._accepted = changed
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])
        self.assertEqual(engine.memory.session.inference.status, "stale")


if __name__ == "__main__":
    unittest.main()
