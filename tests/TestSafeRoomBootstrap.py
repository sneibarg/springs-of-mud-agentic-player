import json
import unittest
from unittest.mock import patch

from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.evidence.RoomAssertion import room_assertions
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.SessionRoom import SessionRoom
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from tests.TestNpcBootstrap import npc_bootstrap


def safe_bootstrap(*, heal=True, defer=True):
    bootstrap, client, player = npc_bootstrap(heal=heal, defer=defer, room_lines=["Temple", "[Exits: none]", "A healer is here."])
    client._replies["consider healer"] = ["Not in this room.", "Don't even think about it."]
    return bootstrap, client, player


class TestSafeRoomBootstrap(unittest.TestCase):
    def test_consider_records_and_publishes_room_safety_before_heal_in_both_modes(self):
        for defer in (True, False):
            for heal in (True, False):
                with self.subTest(defer=defer, heal=heal):
                    bootstrap, client, player = safe_bootstrap(defer=defer, heal=heal)
                    exchange = bootstrap._exchange
                    observed = []

                    def exchanged(command):
                        if command == "heal":
                            observed.append(bootstrap.memory.room_by_id(bootstrap.memory.session.room.room_id).safe_room)
                        return exchange(command)

                    with patch.object(bootstrap, "_exchange", side_effect=exchanged):
                        bootstrap.bootstrap()
                    self.assertEqual(observed, [True] if heal else [])
                    if heal:
                        self.assertLess(client.sent.index("consider healer"), client.sent.index("heal"))
                    journal = bootstrap.memory.session.evidence
                    consider = next(record for record in journal.records if record.kind == "consider")
                    look = next(record for record in journal.records if record.kind == "room")
                    self.assertIsNone(look.payload["room"]["safe_room"])
                    room = bootstrap.memory.room_by_id(bootstrap.memory.session.room.room_id)
                    self.assertTrue(room.safe_room)
                    self.assertEqual(consider.payload["room_updates"][0]["room_id"], room.room_id)
                    self.assertTrue(consider.payload["room_updates"][0]["safe_room"])
                    self.assertIn(consider.observation_id, bootstrap.memory.session.bootstrap.required_ids)
                    adapter = KmEvidenceAdapter(player.name)
                    self.assertFalse(any("som-safe-room" in expression for expression in adapter.plan(look, journal).expressions))
                    plan = adapter.plan(consider, journal)
                    self.assertEqual(plan.status, "mapped")
                    room_ref = WorldFrameNames.from_memory(player.name, bootstrap.memory).room(room.room_id)
                    self.assertTrue(any(room_ref in expression and "(som-safe-room (t))" in expression for expression in plan.expressions))

    def test_safety_survives_look_and_checkpoint_without_inventing_unsafe_from_a_verdict(self):
        bootstrap, client, player = safe_bootstrap(heal=False)
        bootstrap.bootstrap()
        visit = bootstrap.memory.session.room
        room = bootstrap.memory.room_by_id(visit.room_id)
        bootstrap._receive(client._replies["look"], "look")
        healer = bootstrap.memory.current_beings()[0]
        bootstrap.memory.session.pending_action = PendingAction("consider healer", target_id=healer.being_id, room_id=visit.room_id)
        bootstrap._receive(["You can kill a healer naked and weaponless."], "consider healer")
        self.assertTrue(room.safe_room)
        restored = WorkingMemory.from_json(json.loads(json.dumps(bootstrap.memory.to_review())))
        self.assertTrue(restored.room_by_id(room.room_id).safe_room)
        legacy = room.to_review()
        legacy.pop("safe_room")
        self.assertIsNone(SessionRoom.from_json(legacy).safe_room)

    def test_other_consider_reasons_do_not_establish_room_safety(self):
        for response in (["I don't think Mota would approve.", "Don't even think about it."], ["Don't even think about it."], ["You can kill a healer naked and weaponless."]):
            with self.subTest(response=response):
                bootstrap, client, player = safe_bootstrap(heal=False)
                client._replies["consider healer"] = response
                bootstrap.bootstrap()
                self.assertIsNone(bootstrap.memory.room_by_id(bootstrap.memory.session.room.room_id).safe_room)

    def test_unbound_partial_and_interleaved_replies_cannot_mark_a_room_safe(self):
        for context in ("unbound", "other-room", "missing-target", "partial", "unknown-event"):
            with self.subTest(context=context):
                bootstrap, client, player = npc_bootstrap(room_lines=["Temple", "[Exits: none]", "A healer is here."])
                bootstrap.bootstrap()
                room = bootstrap.memory.room_by_id(bootstrap.memory.session.room.room_id)
                healer = bootstrap.memory.current_beings()[0]
                if context != "unbound":
                    bootstrap.memory.session.pending_action = PendingAction("consider healer", target_id="missing" if context == "missing-target" else healer.being_id, room_id="other" if context == "other-room" else room.room_id)
                lines = ["Not in this room.", "Don't even think about it."]
                if context == "unknown-event":
                    lines.append("An inexplicable shimmer appears.")
                bootstrap.observations.receive(lines, "consider healer", origin="gameplay", complete=context != "partial")
                self.assertIsNone(room.safe_room)

    def test_room_assertions_preserve_nullable_and_explicit_safety_flags(self):
        room = SessionRoom("Temple")
        self.assertNotIn("som-safe-room", " ".join(room_assertions("Player-example", [room])))
        for value, symbol in ((True, "t"), (False, "f")):
            room.observe_safety(value)
            self.assertIn(f"(som-safe-room ({symbol}))", " ".join(room_assertions("Player-example", [room])))
        with self.assertRaises(ValueError):
            room.observe_safety("true")

    def test_model_and_malformed_room_safety_cannot_mutate_the_projection(self):
        bootstrap, client, player = safe_bootstrap(heal=False)
        bootstrap.bootstrap()
        journal = bootstrap.memory.session.evidence
        initial = next(record for record in journal.records if record.kind == "room")
        for source, value in (("model", True), ("server", "true")):
            payload = initial.payload
            payload["room"]["safe_room"] = value
            record = journal.append("room", origin="bootstrap", source=source, payload=payload, transferable=True)
            plan = KmEvidenceAdapter(player.name).plan(record, journal)
            self.assertEqual(plan.status, "unsupported")
            self.assertFalse(plan.expressions)
