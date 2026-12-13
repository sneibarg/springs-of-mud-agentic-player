import json
import unittest
from unittest.mock import patch

from som_agentic_player.cli.ControlProtocol import accepted_command
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from tests import TestSessionKeepalive as keepalive_tests
from tests.test_evidence_handoff import _Player, _commands


class TestEvidenceReview(unittest.TestCase):
    def test_healer_and_unknown_frames_move_to_review_with_sources(self):
        keepalive, clock, client, memory = keepalive_tests.TestSessionKeepalive()._ready()
        pipeline = keepalive.observations
        healer = pipeline.feed(["The healer utters the word 'fido'.", "You feel better!"], "", origin="gameplay", prompt="<30hp 10m 10mv>")
        unknown = pipeline.feed(["An inexplicable shimmer appears."], "", origin="gameplay", prompt="<30hp 10m 10mv>")
        journal = memory.session.evidence
        self.assertEqual(journal.review.active_ids(), [healer.observation_id, unknown.observation_id])
        self.assertFalse(journal.pending())
        self.assertFalse(journal.accepted_ids)
        detail = json.loads(PlayerControl(memory=memory).handle("evidence review " + unknown.observation_id))
        self.assertEqual(detail["frame_lines"], ["An inexplicable shimmer appears."])
        self.assertEqual(detail["sources"][0]["lines"], ["An inexplicable shimmer appears."])

    def test_unsupported_and_partial_mappings_leave_handoff_without_submitting_partial_facts(self):
        memory = WorkingMemory()
        journal = memory.session.evidence
        unsupported = journal.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
        partial = journal.append("score", origin="gameplay", payload={"beings": [], "visit": {"current": False}}, transferable=True)
        supported = _commands(memory, ["look"])
        player = _Player()
        handoff = EvidenceHandoff(memory, player, validate=lambda: None)
        result = handoff.tick(reason="bootstrap")
        self.assertEqual(result.status, "blocked")
        self.assertEqual(journal.accepted_ids, {supported.observation_id})
        self.assertEqual(journal.review.active_ids(), [unsupported.observation_id, partial.observation_id])
        self.assertFalse(any("Som-Goal-View" in expression for expression, timeout in player.calls))
        self.assertFalse(journal.pending())
        with patch.object(handoff.adapter, "plan", side_effect=AssertionError("Review evidence was planned again")):
            for attempt in range(100):
                self.assertEqual(handoff.tick(reason="query").status, "blocked")
        control = PlayerControl(memory=memory)
        self.assertIn("Discarded 2", control.handle("evidence discard all"))
        self.assertTrue(handoff.synchronize())
        self.assertEqual(journal.accepted_ids, {supported.observation_id})

    def test_discard_is_scoped_to_review_and_preserves_journal_and_receipts(self):
        memory = WorkingMemory()
        journal = memory.session.evidence
        command = _commands(memory, ["look"])
        raw = journal.append("server_response", origin="gameplay", lines=["A shimmer."], payload={"complete": True})
        journal.defer(raw.observation_id, "Indeterminate")
        before = tuple(journal.records)
        control = PlayerControl(memory=memory)
        self.assertIn("No matching", control.handle("evidence discard " + command.observation_id))
        self.assertIn("Discarded 1", control.handle("evidence discard " + raw.observation_id))
        self.assertEqual(tuple(journal.records), before)
        self.assertEqual(journal.pending(), [command])
        self.assertFalse(journal.accepted_ids)
        self.assertEqual(json.loads(control.handle("evidence review " + raw.observation_id))["status"], "discarded")
        self.assertIn("No matching", control.handle("evidence discard " + raw.observation_id))

    def test_review_and_discard_round_trip_with_archived_sessions(self):
        memory = WorkingMemory()
        old = PlaySession()
        memory.prior_sessions.append(old)
        record = old.evidence.append("observation", origin="gameplay", lines=["old unknown"], transferable=True)
        old.evidence.defer(record.observation_id, "Unknown old frame")
        current = memory.session.evidence.append("server_response", origin="gameplay", lines=["healer"])
        memory.session.evidence.defer(current.observation_id, "Healer")
        memory.session.evidence.review.discard([current.observation_id])
        restored = WorkingMemory.from_json(json.loads(json.dumps(memory.to_review())))
        control = PlayerControl(memory=restored)
        listing = json.loads(control.handle("evidence review"))
        self.assertEqual((listing["pending_review"], listing["discarded"]), (1, 1))
        self.assertTrue(listing["items"][0]["historical"])
        self.assertIn("Discarded 1", control.handle("evidence discard " + record.observation_id))
        self.assertFalse(restored.prior_sessions[0].evidence.pending())
        self.assertFalse(restored.prior_sessions[0].evidence.accepted_ids)

    def test_review_list_is_paged_and_detail_preserves_full_text(self):
        memory = WorkingMemory()
        for index in range(23):
            record = memory.session.evidence.append("server_response", origin="gameplay", lines=["x" * 300])
            memory.session.evidence.defer(record.observation_id, "Unknown")
        control = PlayerControl(memory=memory)
        first = json.loads(control.handle("evidence review"))
        last = json.loads(control.handle("evidence review 20"))
        self.assertEqual((len(first["items"]), first["next_offset"]), (20, 20))
        self.assertEqual((len(last["items"]), last["next_offset"]), (3, None))
        detail = json.loads(control.handle("evidence review " + record.observation_id))
        self.assertEqual(detail["evidence"]["lines"], ["x" * 300])

    def test_legacy_room_review_omits_unrelated_help_without_mutating_checkpoint_evidence(self):
        memory = WorkingMemory()
        journal = memory.session.evidence
        raw = journal.append("server_response", origin="bootstrap", command="look", lines=["Temple", "A marble altar.", "[Exits: south]"])
        room = journal.append("room", origin="bootstrap", command="look", source_ids=[raw.observation_id], payload={"room": {"name": "Temple", "description": "A marble altar."}})
        commands = [{"name": f"command{index}", "help_text": "Large unrelated help " * 100} for index in range(250)]
        response = json.dumps({"name": "Temple", "items": [], "beings": []})
        record = journal.append("model_enrichment", origin="bootstrap", source="model", command="look", lines=[response], source_ids=[room.observation_id], payload={"applied": True, "commands": commands, "items": []})
        journal.defer(record.observation_id, "Optional room interpretation")
        restored = WorkingMemory.from_json(json.loads(json.dumps(memory.to_review())))
        control = PlayerControl(memory=restored)
        reply = control.handle("evidence review " + record.observation_id)
        detail = json.loads(reply)
        self.assertLess(len(reply), 8000)
        self.assertNotIn("commands", detail["evidence"]["payload"])
        self.assertEqual(detail["evidence"]["omitted_payload_fields"], {"commands": 250})
        self.assertEqual(detail["evidence"]["payload"]["applied_fields"], ["items"])
        self.assertEqual(detail["frame_lines"], [response])
        self.assertEqual(detail["sources"][0]["payload"], room.payload)
        self.assertEqual(detail["sources"][1]["lines"], list(raw.lines))
        self.assertEqual(restored.session.evidence.records[-1].payload["commands"], commands)
        self.assertEqual(record.payload["commands"], commands)

    def test_discard_of_required_evidence_does_not_publish_completion(self):
        memory = WorkingMemory()
        progress = memory.session.bootstrap
        progress.begin("Player-account-Example")
        progress.stages = {key: True for key in progress.stages}
        record = memory.session.evidence.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
        progress.require(record.observation_id)
        progress.finish_collection()
        player = _Player()
        handoff = EvidenceHandoff(memory, player, validate=lambda: None)
        handoff.tick(reason="bootstrap")
        PlayerControl(memory=memory).handle("evidence discard all")
        self.assertTrue(handoff.synchronize())
        self.assertEqual(progress.status, "blocked")
        self.assertFalse(progress.ready(memory.session.evidence))
        self.assertFalse(player.calls)

    def test_legacy_journals_default_to_an_empty_queue_and_invalid_dispositions_are_rejected(self):
        journal = EvidenceJournal.from_json({})
        record = journal.append("commands", origin="gameplay", payload={"available": []}, transferable=True)
        with self.assertRaises(ValueError):
            journal.defer("other:1", "Unknown")
        journal.defer(record.observation_id, "Review")
        with self.assertRaises(ValueError):
            journal.acknowledge([record.observation_id])
        data = journal.to_review()
        data["review"]["reasons"]["other:1"] = "Wrong journal"
        with self.assertRaises(ValueError):
            EvidenceJournal.from_json(data)

    def test_control_grammar_accepts_only_explicit_review_and_discard_shapes(self):
        for command in ("evidence review", "evidence review stream:1", "evidence review 20", "evidence discard stream:1", "evidence discard all"):
            self.assertEqual(accepted_command(command), command)
        self.assertEqual(accepted_command("Evidence DISCARD ALL"), "evidence discard all")
        for command in ("evidence", "evidence discard", "evidence discard 1", "evidence discard stream:0", "evidence review ../secret", "evidence discard all now", "evidence review -1"):
            self.assertIsNone(accepted_command(command))
