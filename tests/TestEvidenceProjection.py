import os
import sys
import unittest
from dataclasses import replace
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.evidence.HandoffPolicy import HandoffPolicy
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from tests.test_evidence_handoff import _Player, _commands
from tests.test_gameplay_engine import _Clock


class TestEvidenceProjection(unittest.TestCase):
    def setUp(self):
        self.memory = WorkingMemory()
        self.player = _Player()
        self.clock = _Clock()
        self.adapter = KmEvidenceAdapter(self.player.name)
        self.handoff = EvidenceHandoff(self.memory, self.player, validate=lambda: None, clock=self.clock, adapter=self.adapter)

    def test_large_accepted_prefix_yields_and_eventually_sends_without_replaying(self):
        journal = self.memory.session.evidence
        for index in range(1200):
            _commands(self.memory, ["look"])
        journal.acknowledge(record.observation_id for record in journal.records)
        target = _commands(self.memory, ["save"])
        mapped = []
        original = self.adapter._plan

        def expensive(record, state):
            mapped.append(record.observation_id)
            self.clock.now += 0.1
            return original(record, state)

        with patch.object(self.adapter, "_plan", side_effect=expensive):
            for batch in range(100):
                previous = len(mapped)
                result = self.handoff.tick(reason="query")
                self.assertLessEqual(len(mapped) - previous, 21)
                if result.status == "synchronized":
                    break
            else:
                self.fail("Projection repeatedly exhausted the budget without reaching the pending record")
        self.assertGreater(batch, 0)
        self.assertEqual(len(mapped), 1201)
        self.assertEqual(len(set(mapped)), 1201)
        self.assertIn(target.observation_id, journal.accepted_ids)
        expected = KmEvidenceAdapter(self.player.name).plan(target, journal)
        self.assertEqual([expression for expression, timeout in self.player.calls], list(expected.expressions))

    def test_one_slow_record_keeps_its_finished_plan_for_the_next_batch(self):
        record = _commands(self.memory, [])
        original = self.adapter._plan

        def expensive(record, state):
            self.clock.now += 3
            return original(record, state)

        with patch.object(self.adapter, "_plan", side_effect=expensive) as mapper:
            first = self.handoff.tick(reason="query")
            self.assertEqual(first.status, "pending")
            self.assertEqual(self.player.calls, [])
            self.assertNotIn(record.observation_id, self.memory.session.evidence.accepted_ids)
            self.assertEqual(self.handoff.tick(reason="query").status, "synchronized")
            self.assertEqual(mapper.call_count, 1)
        self.assertEqual(len(self.player.calls), 1)
        self.assertGreater(self.player.calls[0][1], 0)

    def test_projection_record_limit_is_shared_across_the_whole_batch(self):
        self.handoff.policy = replace(self.handoff.policy, max_projection_records=2)
        for index in range(5):
            _commands(self.memory, [])
        with patch.object(self.adapter, "_plan", wraps=self.adapter._plan) as mapper:
            self.assertEqual(self.handoff.tick(reason="query").accepted, 2)
            self.assertEqual(mapper.call_count, 2)
            self.assertEqual(self.handoff.tick(reason="query").accepted, 2)
            self.assertEqual(mapper.call_count, 4)
            self.assertEqual(self.handoff.tick(reason="query").status, "synchronized")
            self.assertEqual(mapper.call_count, 5)

    def test_cached_retry_keeps_expression_receipts_and_prefix_only_meaning(self):
        journal = self.memory.session.evidence
        target = _commands(self.memory, ["look", "north"])
        self.player.fail_at = 2
        expected = KmEvidenceAdapter(self.player.name).plan(target, journal)
        with patch.object(self.adapter, "_plan", wraps=self.adapter._plan) as mapper:
            self.assertEqual(self.handoff.tick(reason="query").status, "failed")
            later = _commands(self.memory, ["save"])
            self.clock.now += 5
            self.handoff.policy = replace(self.handoff.policy, max_observations=1)
            result = self.handoff.tick(reason="query")
            self.assertEqual(result.accepted, 1)
            self.assertEqual(mapper.call_count, 1)
        self.assertEqual([expression for expression, timeout in self.player.calls], [expected.expressions[0], expected.expressions[1], expected.expressions[1], expected.expressions[2]])
        self.assertNotIn(later.observation_id, journal.accepted_ids)

    def test_rewind_rebuilds_an_older_plan_without_future_state(self):
        journal = self.memory.session.evidence
        first = _commands(self.memory, ["look"])
        second = _commands(self.memory, ["save"])
        self.adapter.plan(second, journal)
        self.assertEqual(self.adapter.plan(first, journal), KmEvidenceAdapter(self.player.name).plan(first, journal))
        self.assertEqual(self.adapter.plan(second, journal), KmEvidenceAdapter(self.player.name).plan(second, journal))

    def test_changed_cached_prefix_cannot_hide_a_changed_inflight_plan(self):
        journal = self.memory.session.evidence
        first = _commands(self.memory, ["look"])
        target = _commands(self.memory, ["north"])
        journal.acknowledge([first.observation_id])
        self.player.fail_at = 2
        self.assertEqual(self.handoff.tick(reason="query").status, "failed")
        journal.records[0] = replace(first, payload_json='{"available":["save"]}')
        self.clock.now += 5
        self.assertEqual(self.handoff.tick(reason="query").status, "failed")
        self.assertIn("plan changed", self.handoff.state.last_error)
        self.assertEqual(len(self.player.calls), 2)
        self.assertNotIn(target.observation_id, journal.accepted_ids)

    def test_changed_cached_source_is_revalidated_before_use(self):
        journal = self.memory.session.evidence
        source = journal.append("help_index", origin="bootstrap")
        model = journal.append("model_enrichment", origin="bootstrap", source="model", command="categories", source_ids=(source.observation_id,), payload={"applied": True, "commands": []}, transferable=True)
        self.adapter.plan(model, journal)
        journal.records[0] = replace(source, kind="players")
        with self.assertRaisesRegex(ValueError, "matching server"):
            self.adapter.plan(model, journal)

    def test_truncated_or_replaced_journal_resets_the_projection(self):
        journal = self.memory.session.evidence
        first = _commands(self.memory, ["look"])
        _commands(self.memory, ["save"])
        self.adapter.plan(journal.records[-1], journal)
        journal.records.pop()
        self.assertEqual(self.adapter.plan(first, journal), KmEvidenceAdapter(self.player.name).plan(first, journal))
        other = EvidenceJournal()
        record = other.append("commands", origin="gameplay", payload={"available": []}, transferable=True)
        self.assertEqual(self.adapter.plan(record, other), KmEvidenceAdapter(self.player.name).plan(record, other))

    def test_historical_projection_yields_and_is_seeded_only_once(self):
        history = EvidenceJournal()
        for index in range(7):
            history.append("commands", origin="bootstrap", payload={"available": ["look"]}, transferable=True)
        journal = self.memory.session.evidence
        target = _commands(self.memory, ["save"])
        self.adapter.history = (history,)
        count = 0

        def allowance():
            nonlocal count
            count += 1
            return count % 3 != 0

        with patch.object(self.adapter, "_plan", wraps=self.adapter._plan) as mapper:
            for batch in range(6):
                plan = self.adapter.plan(target, journal, proceed=allowance)
                if plan is not None:
                    break
            self.assertIsNotNone(plan)
            self.assertEqual(mapper.call_count, 8)
        expected = KmEvidenceAdapter(self.player.name, history=(history,)).plan(target, journal)
        self.assertEqual(plan, expected)
        history.records[0] = replace(history.records[0], payload_json='{"available":["north"]}')
        changed = self.adapter.plan(target, journal)
        self.assertNotEqual(changed, plan)
        history.append("commands", origin="bootstrap", payload={"available": ["flee"]}, transferable=True)
        self.assertEqual(self.adapter.plan(target, journal), KmEvidenceAdapter(self.player.name, history=(history,)).plan(target, journal))

    def test_malformed_command_record_cannot_pollute_incremental_state(self):
        journal = self.memory.session.evidence
        broken = journal.append("commands", origin="gameplay", payload={"commands": [{"name": "invented"}], "available": "invalid"}, transferable=True)
        self.assertEqual(self.adapter.plan(broken, journal).status, "unsupported")
        target = _commands(self.memory, ["look"])
        plan = self.adapter.plan(target, journal)
        self.assertNotIn("invented", "\n".join(plan.expressions))
        self.assertEqual(plan, KmEvidenceAdapter(self.player.name).plan(target, journal))

    def test_malformed_world_record_cannot_pollute_incremental_indexes(self):
        journal = self.memory.session.evidence
        broken = journal.append("room", origin="gameplay", payload={"complete": True, "room": {"room_id": "Ghost", "name": ""}}, transferable=True)
        self.assertEqual(self.adapter.plan(broken, journal).status, "unsupported")
        target = journal.append("room", origin="gameplay", payload={"complete": True, "room": {"room_id": "Temple", "name": "Temple"}}, transferable=True)
        plan = self.adapter.plan(target, journal)
        self.assertEqual(plan.status, "mapped")
        self.assertEqual(plan, KmEvidenceAdapter(self.player.name).plan(target, journal))

    def test_recreated_coordinator_rebuilds_in_bounded_chunks_and_keeps_receipts(self):
        journal = self.memory.session.evidence
        for index in range(9):
            _commands(self.memory, [])
        journal.acknowledge(record.observation_id for record in journal.records)
        target = _commands(self.memory, ["look"])
        self.player.fail_at = 2
        self.handoff.tick(reason="query")
        self.assertEqual(self.handoff.state.next_expression[target.observation_id], 1)
        resumed = EvidenceHandoff(self.memory, self.player, validate=lambda: None, clock=self.clock, policy=HandoffPolicy(max_projection_records=3))
        self.player.fail_at = None
        for batch in range(5):
            result = resumed.tick(reason="query")
            if result.status == "synchronized":
                break
        self.assertEqual(result.status, "synchronized")
        self.assertEqual(len(self.player.calls), 3)
        self.assertEqual(self.player.calls[1][0], self.player.calls[2][0])

    def test_projection_limit_validates_overrides(self):
        self.assertEqual(HandoffPolicy.from_json({"maxProjectionRecords": 3}).max_projection_records, 3)
        for invalid in (0, -1, True, 1.5):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                HandoffPolicy(max_projection_records=invalid)

    def test_player_namespace_change_cannot_reuse_a_cached_plan(self):
        journal = self.memory.session.evidence
        record = _commands(self.memory, ["look"])
        original = self.adapter.plan(record, journal)
        self.adapter.player_name = "Player-other-Example"
        changed = self.adapter.plan(record, journal)
        self.assertNotEqual(changed, original)
        self.assertEqual(changed, KmEvidenceAdapter("Player-other-Example").plan(record, journal))

    def test_malformed_gear_source_does_not_erase_or_add_index_entries(self):
        journal = self.memory.session.evidence
        room = journal.append("room", origin="gameplay", payload={"complete": True, "room": {"room_id": "Temple", "name": "Temple"}}, transferable=True)
        source = {"source_id": "existing", "kind": "room", "room_id": "Temple", "item": {"item_id": "ring"}}
        valid = journal.append("gear_sources", origin="gameplay", payload={"sources": [source]}, transferable=True)
        self.adapter.plan(valid, journal)
        previous = self.adapter._projection.state["sources"].copy()
        broken = journal.append("gear_sources", origin="gameplay", payload={"sources": [{**source, "source_id": "invented"}, {**source, "source_id": "invalid", "kind": "unknown"}]}, transferable=True)
        self.assertEqual(self.adapter.plan(broken, journal).status, "unsupported")
        self.assertEqual(self.adapter._projection.state["sources"], previous)

    def test_identity_change_while_mapping_stops_submission_and_acceptance(self):
        _commands(self.memory, [])
        original = self.adapter._plan

        def changed(record, state):
            self.memory.clear()
            return original(record, state)

        with patch.object(self.adapter, "_plan", side_effect=changed):
            self.assertEqual(self.handoff.tick(reason="query").status, "failed")
        self.assertEqual(self.player.calls, [])
        self.assertEqual(self.handoff.journal.accepted_ids, set())


if __name__ == "__main__":
    unittest.main()
