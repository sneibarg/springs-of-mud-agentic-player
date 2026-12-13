import unittest

from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.evidence.KmGearEvidence import source_forms, state_forms
from som_agentic_player.km.KmSyntax import reading_frame, world_frame
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.knowledge.LevelGoal import LevelGoal
from som_agentic_player.knowledge.LevelQuestion import LevelQuestion, MobileReading
from som_agentic_player.knowledge import KnowledgeQuestions
from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.memory.PlayClock import PlayClock
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.observe.ObservationPipeline import ObservationPipeline
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from tests.test_km_evidence_adapter import _room, _room_record
from tests.test_knowledge_gameplay import _route_engine, _route_answers


class TestReadableWorldFrames(unittest.TestCase):
    def test_symbols_include_labels_and_separate_types_players_and_duplicate_identities(self):
        for kind, label, prefix in (("room", "By the Temple Altar", "explored-room-by-the-temple-altar"), ("exit", "Temple north", "room-exit-temple-north"), ("encounter", "a goblin", "mobile-a-goblin"), ("reading", "a goblin", "mobile-reading-a-goblin")):
            with self.subTest(kind=kind):
                subject = world_frame("Player-a", kind, "identity1", label)
                self.assertRegex(subject, rf"^\*som-{prefix}--[0-9a-f]{{24}}$")
                self.assertEqual(subject, world_frame("*Player-a", kind, "identity1", label))
                self.assertNotEqual(subject, world_frame("Player-b", kind, "identity1", label))
                self.assertNotEqual(subject, world_frame("Player-a", kind, "identity2", label))
        for label in ("a/b", "a b", "a_b", "é", "神殿", "bad) (delete", "word" * 100):
            subject = world_frame("Player-a", "room", "id", label)
            self.assertRegex(subject, r"^\*[A-Za-z0-9_-]+$")
            self.assertLess(len(subject), 140)
        for kind, identifier, label in (("unsupported", "id", "name"), ("room", "", "name"), ("room", "id", "")):
            with self.assertRaises(ValueError):
                world_frame("Player-a", kind, identifier, label)

    def test_world_indexes_link_to_readable_rooms_exits_mobiles_and_readings(self):
        journal = EvidenceJournal(stream_id="world")
        adapter = KmEvidenceAdapter("Player-a")
        room = {**_room("R1", [{"exit_id": "E", "direction": "north", "requires_open": False, "requires_unlock": False}]), "name": "Temple Altar"}
        beings = [{"being_id": identifier, "name": "a goblin", "kind": "mobile", "room_id": "R1"} for identifier in ("M1", "M2")]
        record = _room_record(journal, room, beings)
        plan = adapter.plan(record, journal)
        self.assertEqual(plan.status, "mapped")
        output = "\n".join(plan.expressions)
        names = WorldFrameNames("Player-a", {"R1": "Temple Altar"}, {"M1": "a goblin", "M2": "a goblin"})
        for subject in (names.room("R1"), names.exit(record.observation_id, "E", "north", "R1"), names.mobile("M1"), names.mobile("M2"), names.reading(record.observation_id, "M1", "a goblin")):
            self.assertIn(subject, output)
        self.assertNotEqual(names.mobile("M1"), names.mobile("M2"))
        self.assertIn(f"(som-mobile-last-room ({names.room('R1')}))", output)
        self.assertEqual(KmEvidenceAdapter("Player-a").plan(record, journal), plan)

    def test_first_labels_preserve_identity_after_later_description_changes(self):
        journal = EvidenceJournal()
        adapter = KmEvidenceAdapter("Player-a")
        first = _room_record(journal, {**_room(), "name": "Original Temple"}, [{"being_id": "M", "name": "a goblin", "kind": "mobile", "room_id": "R1"}])
        renamed = _room_record(journal, {**_room(), "name": "Renamed Temple"}, [{"being_id": "M", "name": "the old goblin", "kind": "mobile", "room_id": "R1"}])
        original = "\n".join(adapter.plan(first, journal).expressions)
        updated = "\n".join(adapter.plan(renamed, journal).expressions)
        names = WorldFrameNames("Player-a", {"R1": "Original Temple"}, {"M": "a goblin"})
        for symbol in (names.room("R1"), names.mobile("M")):
            self.assertIn(symbol, original)
            self.assertIn(symbol, updated)
        self.assertIn('(som-place-name ("Renamed Temple"))', updated)
        self.assertIn('(som-mobile-name ("the old goblin"))', updated)
        self.assertNotEqual(names.reading(first.observation_id, "M", "a goblin"), names.reading(renamed.observation_id, "M", "a goblin"))

    def test_model_readings_are_readable_and_unique_per_request_and_position(self):
        request = InferenceRequest.create("level", player_name="Player-a", session_id="session")
        question = LevelQuestion(LevelGoal(2, "steady", 0), PlayClock(), [MobileReading("a goblin"), MobileReading("a goblin")], [], areas_known=False, flee_hp=20, request=request)
        output = "\n".join(question.expressions())
        for index in (1, 2):
            self.assertIn(reading_frame(request, "a goblin", index), output)
        self.assertNotEqual(reading_frame(request, "a goblin", 1), reading_frame(request, "a goblin", 2))
        self.assertNotEqual(reading_frame(request, "a goblin", 1), reading_frame(InferenceRequest.create("level", player_name="Player-a"), "a goblin", 1))

    def test_query_and_gear_references_use_the_same_captured_world_names(self):
        memory = WorkingMemory()
        observations = ObservationPipeline(memory, WorldKnowledge())
        observations.receive(["Temple Altar", "[Exits: north]", "A goblin is here."], "look", origin="gameplay")
        room_id = memory.session.room.room_id
        being = memory.current_beings()[0]
        names = WorldFrameNames.from_memory("Player-a", memory)
        record = next(record for record in memory.session.evidence.records if record.kind == "room")
        output = "\n".join(KmEvidenceAdapter("Player-a").plan(record, memory.session.evidence).expressions)
        self.assertIn(names.room(room_id), output)
        self.assertIn(names.mobile(being.being_id), output)
        route = KnowledgeQuestions.route(InferenceRequest.create("route", player_name="Player-a"), room_id, room_id, names=names)
        self.assertIn(names.room(room_id), route.expressions()[0])
        aggression = KnowledgeQuestions.aggression(InferenceRequest.create("aggression", player_name="Player-a"), room_id, room_id, names=names)
        self.assertIn(names.room(room_id), aggression.expressions()[0])
        payload = {"state_id": "gear", "confirmed": True, "owned": [], "equipped": [], "coins": 0, "room_id": room_id, "level": 1, "defeated": [being.being_id]}
        gear = "\n".join(state_forms("Player-a", "stream:1", payload, names=names))
        self.assertIn(names.room(room_id), gear)
        self.assertIn(names.mobile(being.being_id), gear)
        sources = {"sources": [{"source_id": "offer", "kind": "mobile", "holder_id": being.being_id, "item": {"item_id": "sword"}, "room_id": room_id}]}
        self.assertIn(names.mobile(being.being_id), "\n".join(source_forms("Player-a", "stream:2", sources, {}, names=names)))

    def test_failed_record_does_not_seed_later_readable_labels(self):
        journal = EvidenceJournal()
        adapter = KmEvidenceAdapter("Player-a")
        broken = _room_record(journal, {**_room(), "name": "Wrong Name"}, [{"being_id": "M", "name": "Wrong Mob", "kind": "mobile", "room_id": "R1", "aggressive": "bad"}])
        self.assertEqual(adapter.plan(broken, journal).status, "unsupported")
        good = _room_record(journal, {**_room(), "name": "Right Name"})
        output = "\n".join(adapter.plan(good, journal).expressions)
        self.assertIn(world_frame("Player-a", "room", "R1", "Right Name"), output)
        self.assertNotIn(world_frame("Player-a", "room", "R1", "Wrong Name"), output)

    def test_gameplay_route_uses_readable_exit_and_destination_references(self):
        engine, client, player, edge, reference, far = _route_engine()
        room_id = engine.memory.session.room.room_id
        names = WorldFrameNames.from_memory(player.name, engine.memory)
        record = engine.memory.session.evidence.records[-1]
        reference = names.exit(record.observation_id, edge.exit_id, edge.direction, room_id)
        far = names.room(edge.destination_id)
        player.answers = _route_answers(reference, far)
        client.on_send["north"] = ["Cellar", "A dark cellar.", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["north"])
        self.assertEqual(engine.memory.session.room.room_id, edge.destination_id)

    def test_memory_resolver_keeps_first_accepted_labels_and_ignores_unaccepted_labels(self):
        memory = WorkingMemory()
        room = memory.remember_room("Current Name", room_id="R1")
        first = _room_record(memory.session.evidence, {**_room(), "name": "First Name"})
        memory.session.evidence.acknowledge([first.observation_id])
        _room_record(memory.session.evidence, {**_room(), "name": "Unaccepted Name"})
        names = WorldFrameNames.from_memory("Player-a", memory)
        self.assertEqual(names.room(room.room_id), world_frame("Player-a", "room", "R1", "First Name"))
