import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from tests.test_evidence_handoff import _Player, _commands


class TestCommandPublication(unittest.TestCase):
    def test_large_bootstrap_publishes_only_the_changed_command_per_help_or_model(self):
        journal = EvidenceJournal(stream_id="bootstrap")
        names = [f"command{index}" for index in range(160)]
        first = journal.append("commands", origin="bootstrap", payload={"available": names}, transferable=True)
        adapter = KmEvidenceAdapter("Player-account-Example")
        plans = [adapter.plan(first, journal)]
        metadata = {name: {"name": name} for name in names}
        subjects = {name: plans[0].expressions[index].split()[0][1:] for index, name in enumerate(names)}
        for name in names:
            raw = journal.append("help", origin="bootstrap", command=f"help {name}", payload={"command": name, "text": f"Raw help for {name}."}, transferable=True)
            metadata[name] = {"name": name, "help_text": f"Enriched help for {name}.", "category": "information"}
            model = journal.append("model_enrichment", origin="bootstrap", source="model", command=f"help {name}", source_ids=(raw.observation_id,), payload={"applied": True, "commands": list(metadata.values())}, transferable=True)
            for record in (raw, model):
                plan = adapter.plan(record, journal)
                self.assertEqual(plan.status, "mapped")
                self.assertEqual(len(plan.expressions), 1)
                self.assertIn(f"(som-command-name ({name}))", plan.expressions[0])
                self.assertEqual(subjects[name], plan.expressions[0].split()[0][1:])
                self.assertNotIn("(som-known-command (", plan.expressions[0])
                plans.append(plan)
        self.assertEqual(sum(len(plan.expressions) for plan in plans), 160 * 3 + 1)
        self.assertEqual(len({expression.split()[0][1:] for plan in plans for expression in plan.expressions if "(instance-of (Som-Known-Command))" in expression}), 160)
        self.assertEqual(adapter.plan(model, journal), KmEvidenceAdapter(adapter.player_name).plan(model, journal))
        self.assertFalse(journal.accepted_ids)

    def test_identical_metadata_and_command_refresh_are_acknowledged_without_http_calls(self):
        memory = WorkingMemory()
        player = _Player()
        handoff = EvidenceHandoff(memory, player, validate=lambda: None)
        first = _commands(memory, ["look"])
        raw = memory.session.evidence.append("help", origin="bootstrap", command="help look", payload={"command": "look", "text": "Look around."}, transferable=True)
        handoff.tick(reason="bootstrap")
        previous = list(player.calls)
        unchanged_help = memory.session.evidence.append("help", origin="bootstrap", command="help look", payload={"command": "look", "text": "Look around."}, transferable=True)
        model = memory.session.evidence.append("model_enrichment", origin="bootstrap", source="model", command="help look", source_ids=(unchanged_help.observation_id,), payload={"applied": True, "commands": [{"name": "look", "help_text": "Look around."}]}, transferable=True)
        refresh = _commands(memory, ["look"])
        result = handoff.tick(reason="bootstrap")
        self.assertEqual(result.status, "synchronized")
        self.assertEqual(result.expressions, 0)
        self.assertEqual(result.accepted, 3)
        self.assertEqual(player.calls, previous)
        self.assertEqual(memory.session.evidence.accepted_ids, {record.observation_id for record in (first, raw, unchanged_help, model, refresh)})
        self.assertFalse(memory.session.handoff.blocked)

    def test_membership_reorder_revocation_and_reenable_reuse_existing_descriptions(self):
        journal = EvidenceJournal()
        adapter = KmEvidenceAdapter("Player-account-Example")
        initial = journal.append("commands", origin="bootstrap", payload={"available": ["look", "north"]}, transferable=True)
        plan = adapter.plan(initial, journal)
        subjects = [expression.split()[0][1:] for expression in plan.expressions[:-1]]
        for names, ordered in ((["north", "look"], subjects[::-1]), ([], []), (["look"], subjects[:1])):
            record = journal.append("commands", origin="gameplay", payload={"available": names}, transferable=True)
            plan = adapter.plan(record, journal)
            self.assertEqual(len(plan.expressions), 1)
            self.assertIn("(som-known-command ((:seq" + "".join(" " + subject for subject in ordered) + ")))", plan.expressions[0])
            self.assertNotIn("Som-Known-Command", plan.expressions[0])

    def test_index_only_metadata_emits_one_description_and_cannot_grant_availability(self):
        journal = EvidenceJournal()
        adapter = KmEvidenceAdapter("Player-account-Example")
        initial = journal.append("commands", origin="bootstrap", payload={"available": ["look"]}, transferable=True)
        adapter.plan(initial, journal)
        record = journal.append("help", origin="bootstrap", payload={"command": "!", "text": "Repeat the last command."}, transferable=True)
        plan = adapter.plan(record, journal)
        self.assertEqual(len(plan.expressions), 1)
        self.assertNotIn("(som-known-command (", plan.expressions[0])

    def test_historical_cache_does_not_suppress_a_new_streams_availability_publication(self):
        history = EvidenceJournal(stream_id="old")
        history.append("commands", origin="bootstrap", payload={"available": ["look"]}, transferable=True)
        journal = EvidenceJournal(stream_id="new")
        record = journal.append("commands", origin="restore", payload={"available": ["look"]}, transferable=True)
        plan = KmEvidenceAdapter("Player-account-Example", history=(history,)).plan(record, journal)
        self.assertEqual(len(plan.expressions), 2)
        self.assertIn("(som-known-command (", plan.expressions[-1])

    def test_noop_is_not_acknowledged_before_its_predecessor_finishes(self):
        memory = WorkingMemory()
        player = _Player()
        player.fail_at = 2
        first = _commands(memory, ["look"])
        unchanged = _commands(memory, ["look"])
        handoff = EvidenceHandoff(memory, player, validate=lambda: None)
        result = handoff.tick(reason="bootstrap")
        self.assertEqual(result.status, "failed")
        self.assertFalse(memory.session.evidence.accepted_ids)
        player.fail_at = None
        handoff = EvidenceHandoff(memory, player, validate=lambda: None)
        result = handoff.tick(reason="bootstrap")
        self.assertEqual(result.status, "synchronized")
        self.assertEqual(result.expressions, 1)
        self.assertEqual(memory.session.evidence.accepted_ids, {first.observation_id, unchanged.observation_id})
        self.assertEqual(player.calls[1][0], player.calls[2][0])

    def test_malformed_record_rolls_back_cached_descriptions_and_index(self):
        journal = EvidenceJournal()
        adapter = KmEvidenceAdapter("Player-account-Example")
        first = journal.append("commands", origin="bootstrap", payload={"available": ["look"]}, transferable=True)
        adapter.plan(first, journal)
        broken = journal.append("help", origin="bootstrap", payload={"command": "look", "text": "New help.", "events": None}, transferable=True)
        self.assertEqual(adapter.plan(broken, journal).status, "unsupported")
        valid = journal.append("help", origin="bootstrap", payload={"command": "look", "text": "New help."}, transferable=True)
        plan = adapter.plan(valid, journal)
        self.assertEqual(plan.status, "mapped")
        self.assertEqual(len(plan.expressions), 1)
        self.assertEqual(plan, KmEvidenceAdapter(adapter.player_name).plan(valid, journal))

    def test_fresh_stream_replaces_absent_metadata_explicitly(self):
        old = EvidenceJournal(stream_id="old")
        record = old.append("commands", origin="bootstrap", payload={"available": ["down"], "commands": [{"name": "down", "category": "movement", "help_text": "Old help."}]}, transferable=True)
        old_plan = KmEvidenceAdapter("Player-account-Example").plan(record, old)
        fresh = EvidenceJournal(stream_id="fresh")
        record = fresh.append("commands", origin="bootstrap", payload={"available": ["down"]}, transferable=True)
        fresh_plan = KmEvidenceAdapter("Player-account-Example").plan(record, fresh)
        self.assertEqual(old_plan.expressions[0].split()[0], fresh_plan.expressions[0].split()[0])
        self.assertIn("(som-command-category (nil))", fresh_plan.expressions[0])
        self.assertIn("(som-command-help (nil))", fresh_plan.expressions[0])
