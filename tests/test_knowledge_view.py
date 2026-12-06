import json
import os
import sys
import unittest
from dataclasses import asdict
from fractions import Fraction
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from som_agentic_player.km import KmReader as km
from som_agentic_player.knowledge.KnowledgeResult import KnowledgeResult
from som_agentic_player.knowledge.LevelGoal import LevelGoal
from som_agentic_player.knowledge.LevelQuestion import LevelQuestion
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge


class _Player:
    def __init__(self):
        self.name = "Player-test-Example"
        self.answers = []
        self.queries = []
        self.assertions = []
        self.callback = None

    def query(self, expression):
        self.queries.append(expression)
        if self.callback is not None:
            self.callback()
        value = self.answers.pop(0)
        return value if isinstance(value, KmAnswer) else KmAnswer(True, value)

    def assert_expression(self, expression):
        self.assertions.append(expression)
        return KmAnswer(True, "t")


def _level_results(attempt):
    return [KmAnswer(True, value) for value in ("(steady)", "(0)", "(10)", attempt)]


class TestKmReader(unittest.TestCase):
    def test_nil_empty_sequence_string_and_symbol_are_distinct(self):
        self.assertIsNone(km.value("nil"))
        self.assertIsNone(km.value("()"))
        self.assertEqual(km.sequence(km.value("((:seq))")), ())
        self.assertEqual(km.value('("")'), "")
        self.assertEqual(km.value('("nil")'), "nil")
        self.assertIsInstance(km.value("(|nil|)"), km.KmSymbol)
        self.assertIsNone(km.boolean(None))
        self.assertFalse(km.boolean(km.value("(f)")))
        with self.assertRaises(ValueError):
            km.boolean(km.value('("f")'))

    def test_nested_rows_escapes_unicode_barred_symbols_and_numbers(self):
        node = km.value('((:seq (:args *A "say \\"hi\\"\\\\path" nil (:seq north)) (:args |_odd name| 3/2 -2)))')
        first, second = km.sequence(node)
        self.assertEqual(km.row(first, 4)[1], 'say "hi"\\path')
        self.assertEqual(km.row(second, 3)[1], Fraction(3, 2))
        self.assertEqual(km.reference(km.row(second, 3)[0]), "_odd name")
        self.assertEqual(km.text(km.value('("雪")')), "雪")

    def test_generated_frames_and_empty_text_are_not_confused_with_absence(self):
        self.assertEqual(km.reference(km.value("(_Som-Gear-Step15)")), "_Som-Gear-Step15")
        self.assertEqual(km.integer(km.value("(0)")), 0)
        self.assertEqual(km.text(km.value('("")')), "")
        with self.assertRaises(ValueError):
            km.reference(km.value('("*A")'))

    def test_malformed_truncated_and_unsupported_reader_forms_fail_closed(self):
        for value in ("", "(", '("bad)', "(a) trailing", "#.(run)", "'a", "(1/0)", ")", "(" * 70 + ")" * 70):
            with self.subTest(value=value[:30]), self.assertRaises(ValueError):
                km.parse(value)

    def test_level_attempts_decode_escaped_names_once_and_require_complete_rows(self):
        decision = LevelQuestion.read(_level_results('((:seq (:args survey "info / chat" consider "a \\"rat\\"\\\\tail") (:args survey other save "")))'))
        self.assertEqual(decision.attempts[0].command(), 'consider a "rat"\\tail')
        self.assertEqual(decision.attempts[1].command(), "save")
        quoted = LevelQuestion.read(_level_results('((:args survey objects consider "\\"rat\\""))'))
        self.assertEqual(quoted.attempts[0].command(), 'consider "rat"')
        with self.assertRaises(ValueError):
            LevelQuestion.read(_level_results('((:seq (:args survey other save)))'))


class TestKnowledgeView(unittest.TestCase):
    def setUp(self):
        self.memory = WorkingMemory()
        self.knowledge = WorldKnowledge()
        self.player = _Player()
        self.settings = {"risk": "steady"}
        self.knowledge.bind_queries(self.memory, self.player, inputs=lambda: self.settings)

    def commands(self, *, refresh=False):
        self.player.answers = ['((:seq *Cmd))', '((:seq (:args *Cmd look nil "Read \\"this\\"." t)))']
        return self.knowledge.read_commands(refresh=refresh)

    def test_learned_commands_are_typed_narrow_queries_not_availability_grants(self):
        result = self.commands()
        self.assertEqual(result.status, "value")
        self.assertEqual(result.value[0].name, "look")
        self.assertEqual(result.value[0].help_text, 'Read "this".')
        self.assertIsNone(result.value[0].category)
        self.assertTrue(result.value[0].allowed)
        self.assertFalse(self.memory.session.commands_observed)
        self.assertEqual(self.knowledge.command_records(), [])
        self.assertEqual(len(self.player.queries), 2)
        self.assertEqual(self.player.assertions, [])
        self.assertEqual(result.origin, "km")
        self.assertIsNotNone(result.request)

    def test_nil_and_explicit_empty_command_catalogs_remain_distinct(self):
        self.player.answers = ["nil", "nil"]
        absent = self.knowledge.read_commands()
        self.player.answers = ["((:seq))", "((:seq))"]
        empty = self.knowledge.read_commands(refresh=True)
        self.assertEqual((absent.status, absent.value), ("nil", None))
        self.assertEqual((empty.status, empty.value), ("empty", ()))
        with self.assertRaises(TypeError):
            bool(empty)

    def test_cached_conclusion_survives_an_unrelated_query_without_new_requests(self):
        commands = self.commands()
        self.player.answers = ["((:seq))", "nil"]
        route = self.knowledge.route("A", "A")
        count = len(self.player.queries)
        self.assertEqual(route.status, "empty")
        self.assertTrue(self.knowledge.is_current(commands))
        self.assertIs(self.knowledge.read_commands(), commands)
        self.assertEqual(len(self.player.queries), count)

    def test_local_mutations_and_manual_invalidation_revoke_cached_results(self):
        result = self.commands()
        revision = self.knowledge.revision
        self.knowledge.commands.remember("north")
        self.assertGreater(self.knowledge.revision, revision)
        self.assertFalse(self.knowledge.is_current(result))
        self.assertEqual(self.knowledge.conclusions[result.query_key].status, "stale")
        result = self.commands()
        self.knowledge.invalidate("Remote maintenance")
        self.assertFalse(self.knowledge.is_current(result))

    def test_observation_goal_and_session_changes_invalidate_cached_facts(self):
        result = self.commands()
        self.memory.session.note_score(2, 0, 200, 30, 30, "standing")
        self.assertFalse(self.knowledge.is_current(result))
        self.assertEqual(self.knowledge.conclusions[result.query_key].status, "stale")
        result = self.commands()
        self.settings["risk"] = "cautious"
        self.assertFalse(self.knowledge.is_current(result))
        result = self.commands()
        self.memory.clear()
        self.assertFalse(self.knowledge.is_current(result))

    def test_refresh_replaces_result_and_serialized_results_do_not_restore_authority(self):
        first = self.commands()
        second = self.commands(refresh=True)
        self.assertNotEqual(first.request.request_id, second.request.request_id)
        self.assertGreater(second.query_revision, first.query_revision)
        self.assertFalse(self.knowledge.is_current(first))
        clone = KnowledgeResult.from_json(json.loads(json.dumps(asdict(second))))
        self.assertEqual(clone, second)
        self.assertFalse(self.knowledge.is_current(clone))

    def test_invalid_rows_and_reasoning_errors_never_become_empty_success(self):
        self.player.answers = ['((:seq *Cmd))', '((:seq (:args *Cmd look)))']
        self.assertEqual(self.knowledge.read_commands().status, "invalid")
        self.player.answers = [KmAnswer(True, "nil", errors=("reasoning failed",))]
        result = self.knowledge.read_commands(refresh=True)
        self.assertEqual(result.status, "failed")
        self.assertIsNone(result.value)

    def test_changed_input_during_query_returns_stale_not_partial_facts(self):
        self.player.answers = ["nil"]
        self.player.callback = lambda: self.memory.session.note_score(2, 0, 100, 30, 30, "standing")
        result = self.knowledge.read_commands()
        self.assertEqual(result.status, "stale")
        self.assertIsNone(result.value)

    def test_area_choice_preserves_absence_empty_candidates_and_typed_choice(self):
        self.player.answers = ["((:seq *Area))", "((:seq *Area))", '((:args *Area "Temple" 1 5))']
        result = self.knowledge.choose_area(1)
        self.assertEqual(result.status, "value")
        self.assertEqual((result.value.name, result.value.level_low), ("Temple", 1))
        self.player.answers = ["((:seq *Area))", "((:seq))", "nil"]
        self.assertEqual(self.knowledge.choose_area(9).status, "empty")
        self.player.answers = ["nil", "nil", "nil"]
        self.assertEqual(self.knowledge.choose_area(1, refresh=True).status, "nil")

    def test_route_is_an_ordered_proposal_with_unknown_flags_preserved(self):
        before = self.memory.session.room.to_review()
        self.player.answers = ['((:seq *E1 *E2))', '((:seq (:args *E1 north *B nil f) (:args *E2 east *C t f)))']
        result = self.knowledge.route("A", "C")
        self.assertEqual(result.status, "value")
        self.assertEqual([step.direction for step in result.value.steps], ["north", "east"])
        self.assertIsNone(result.value.steps[0].requires_open)
        self.assertFalse(result.value.steps[0].requires_unlock)
        self.assertEqual(self.memory.session.room.to_review(), before)
        self.assertEqual(KnowledgeResult.from_json(json.loads(json.dumps(asdict(result)))), result)

    def test_route_nil_differs_from_same_room_empty_route_and_bad_membership(self):
        self.player.answers = ["nil", "nil"]
        self.assertEqual(self.knowledge.route("A", "B").status, "nil")
        self.player.answers = ["((:seq))", "nil"]
        self.assertEqual(self.knowledge.route("A", "A").status, "empty")
        self.player.answers = ['((:seq *E))', '((:seq (:args *Other north *B f f)))']
        self.assertEqual(self.knowledge.route("A", "B", refresh=True).status, "invalid")

    def test_mobile_destination_is_historical_and_missing_evidence_is_explicit(self):
        goal = LevelGoal(3, "steady", 0)
        self.player.answers = ['(ready)', '(*Rat)', '(*LastRoom)', '((:seq *E))', '((:seq))']
        result = self.knowledge.mobile_destination("Origin", goal)
        self.assertEqual(result.status, "value")
        self.assertEqual(result.value.room_frame, "*LastRoom")
        self.assertEqual(self.memory.current_beings(), [])
        self.player.answers = ['(ready)', 'nil', 'nil', 'nil', '((:seq *Unknown))']
        result = self.knowledge.mobile_destination("Origin", goal, refresh=True)
        self.assertEqual(result.status, "incomplete")
        self.assertEqual(result.value.evidence_needed, ("*Unknown",))

    def test_mobile_goal_completion_does_not_become_a_destination(self):
        self.player.answers = ['(met)', 'nil', 'nil', 'nil', 'nil']
        result = self.knowledge.mobile_destination("Origin", LevelGoal(1, "steady", 0))
        self.assertEqual(result.status, "complete")
        self.assertIsNone(result.value.room_frame)

    def test_gear_blocked_complete_and_planned_are_distinct_and_never_update_ownership(self):
        before = self.memory.session.room.to_review()
        self.player.answers = ['(blocked)', 'nil', 'nil', 'nil', 'nil', 'nil']
        blocked = self.knowledge.gear_recovery(["sword"])
        self.assertEqual(blocked.status, "blocked")
        self.assertIsNone(blocked.value.strategy)
        self.player.answers = ['(complete)', '((:seq))', 'nil', 'nil', '(0)', '(*Observed)']
        complete = self.knowledge.gear_recovery(["sword"], refresh=True)
        self.assertEqual(complete.status, "complete")
        self.assertEqual(complete.value.strategy, ())
        self.player.answers = ['(planned)', '((:seq _Step))', '((:seq (:args _Step buy *Sword *Shop (:seq *East) 3)))', '(_Step)', '(3)', '(_Projection)']
        planned = self.knowledge.gear_recovery(["sword"], refresh=True)
        self.assertEqual(planned.status, "planned")
        self.assertEqual(planned.value.strategy[0].route_frames, ("*East",))
        self.assertEqual(planned.value.projected_state_frame, "_Projection")
        self.assertEqual(self.memory.session.room.to_review(), before)
        self.assertEqual(KnowledgeResult.from_json(json.loads(json.dumps(asdict(planned)))), planned)

    def test_inconsistent_completed_gear_strategy_is_invalid(self):
        self.player.answers = ['(complete)', 'nil', 'nil', 'nil', '(0)', '(*Observed)']
        self.assertEqual(self.knowledge.gear_recovery([]).status, "invalid")

    def test_unbound_and_unsynchronized_queries_are_typed_unavailable_or_blocked(self):
        self.assertEqual(WorldKnowledge().read_commands().status, "unavailable")
        handoff = SimpleNamespace(guard=lambda: None, synchronize=lambda: False)
        self.knowledge.bind_queries(self.memory, self.player, handoff)
        result = self.knowledge.read_commands()
        self.assertEqual(result.status, "blocked")
        self.assertEqual(self.player.queries, [])

    def test_apply_bootstrap_preserves_legacy_shape_and_does_not_grant_live_state(self):
        result = self.commands()
        body = WorldKnowledge().to_checkpoint()
        before = self.knowledge.to_checkpoint()
        with self.assertRaises(ValueError):
            self.knowledge.apply_checkpoint({**body, "players": [{"name": "Bad", "level": "invalid"}]})
        self.assertEqual(self.knowledge.to_checkpoint(), before)
        self.assertTrue(self.knowledge.is_current(result))
        body["commands"] = [{"name": "look", "helpText": "Observe."}]
        body["room"] = {"name": "Old Temple", "exits": ["north"]}
        self.knowledge.apply_checkpoint(body)
        self.assertEqual(self.knowledge.command_records()[0].help_text, "Observe.")
        self.assertFalse(self.memory.session.commands_observed)
        self.assertFalse(self.memory.session.room.current)
        self.assertFalse(self.knowledge.is_current(result))
        wire = self.knowledge.to_checkpoint()
        self.assertEqual(set(wire), set(body))
        self.assertNotIn("conclusions", wire)
        self.assertEqual(json.loads(json.dumps(self.knowledge.to_review()))["conclusions"][0]["status"], "stale")


if __name__ == "__main__":
    unittest.main()
