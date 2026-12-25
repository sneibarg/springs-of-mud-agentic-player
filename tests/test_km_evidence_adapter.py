import json
import os
import sys
import unittest
from dataclasses import asdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.evidence.EvidenceMapping import EvidenceMapping
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.km.KmSyntax import area_frame, character_bond, character_frame, command_frame, frame, km_string, player_frame, seq, token, unwrap, world_frame
from som_agentic_player.knowledge.PlayerSituation import PlayerSituation
from som_agentic_player.observe.ObservationPipeline import ObservationPipeline
from som_agentic_player.knowledge.WorldKnowledge import PlayerRecord, WorldKnowledge


def _record(journal, kind, payload, **kwargs):
    return journal.append(kind, origin="gameplay", payload=payload, transferable=True, **kwargs)


def _room(identifier="R1", exits=None):
    return {"room_id": identifier, "name": "Temple", "exit_records": exits or []}


def _visit(identifier="R1", fresh=(), current=True):
    return {"room_id": identifier, "current": current, "fresh": list(fresh)}


def _room_record(journal, room=None, beings=(), **extra):
    room = room or _room()
    return _record(journal, "room", {"room": room, "visit": _visit(room["room_id"]), "complete": True, "beings": list(beings), **extra})


class TestKmEvidenceAdapter(unittest.TestCase):
    def setUp(self):
        self.journal = EvidenceJournal(stream_id="session")
        self.adapter = KmEvidenceAdapter("Player-account-Example")

    def plan(self, record):
        return self.adapter.plan(record, self.journal)

    def text(self, record):
        return "\n".join(self.plan(record).expressions)

    def test_km_encoding_handles_reserved_tokens_quotes_unicode_and_identity_collisions(self):
        self.assertEqual(token("north"), "north")
        self.assertEqual(token("where"), '"where"')
        self.assertEqual(token("delete"), '"delete"')
        self.assertEqual(token("NIL"), '"NIL"')
        self.assertEqual(token("WHERE"), '"WHERE"')
        self.assertEqual(km_string('say "hi"\\\nnext'), '"say \\"hi\\"\\\\ next"')
        self.assertNotEqual(frame("Player-a", "room", "é"), frame("Player-a", "room", "e"))
        self.assertNotEqual(frame("Player-a", "room", "a:b"), frame("Player-a", "room", "a_b"))
        self.assertEqual(seq([]), "(:seq)")
        self.assertEqual(unwrap(" ((:seq north)) "), "(:seq north)")
        for bad in ("Global", "a) (delete", "", "Player a"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                player_frame(bad)

    def test_commands_keep_server_order_and_replace_with_explicit_empty_membership(self):
        first = _record(self.journal, "commands", {"available": ["where", "look", "north"]})
        result = self.plan(first)
        expected = [command_frame(self.adapter.player_name, name, first.observation_id) for name in ("where", "look", "north")]
        self.assertEqual(result.status, "mapped")
        self.assertIn(seq(expected), result.expressions[-1])
        self.assertIn('(som-command-name ("where"))', self.text(first))
        self.assertTrue(all(" now-has " in form for form in result.expressions))
        last = _record(self.journal, "commands", {"available": []})
        self.assertIn("(som-known-command ((:seq)))", self.plan(last).expressions[-1])

    def test_help_and_model_categories_do_not_grant_availability(self):
        commands = _record(self.journal, "commands", {"available": ["look"]})
        help_page = _record(self.journal, "help", {"command": "invented", "text": 'Read "this"\\\nnext.'})
        output = self.text(help_page)
        self.assertIn('(som-command-help ("Read \\"this\\"\\\\ next."))', output)
        self.assertNotIn("(som-known-command (", output)
        model = _record(self.journal, "model_enrichment", {"applied": True, "commands": [{"name": "invented", "category": "movement"}]}, source="model", source_ids=[commands.observation_id], command="commands")
        self.assertIn("(som-command-category (movement))", self.text(model))
        self.assertNotIn("(som-known-command (", self.text(model))

    def test_metadata_without_command_observation_has_no_availability_index(self):
        record = _record(self.journal, "help", {"command": "look", "text": "Look around."})
        self.assertNotIn("(som-known-command (", self.text(record))

    def test_plan_is_deterministic_after_newer_records_and_never_acknowledges(self):
        record = _record(self.journal, "commands", {"available": ["look"]})
        first = self.plan(record)
        _record(self.journal, "commands", {"available": []})
        self.assertEqual(self.plan(record), first)
        self.assertEqual(self.journal.accepted_ids, set())
        self.assertEqual(EvidenceMapping.from_json(json.loads(json.dumps(asdict(first)))), first)

    def test_command_frames_are_player_owned_and_stable_across_streams(self):
        record = _record(self.journal, "commands", {"available": ["look"]})
        other = KmEvidenceAdapter("Player-other-Example").plan(record, self.journal)
        self.assertNotEqual(other.expressions, self.plan(record).expressions)
        other_journal = EvidenceJournal(stream_id="other")
        other_record = _record(other_journal, "commands", {"available": ["look"]})
        self.assertEqual(self.adapter.plan(other_record, other_journal).expressions, self.plan(record).expressions)
        self.assertNotEqual(other_record.observation_id, record.observation_id)
        with self.assertRaises(ValueError):
            self.adapter.plan(record, other_journal)

    def test_areas_preserve_order_and_do_not_become_explored(self):
        record = _record(self.journal, "listed_areas", {"areas": [{"name": "B", "author": "Romy", "level_range": "1-5"}, {"name": "A", "level_range": ""}]})
        output = self.text(record)
        self.assertIn("(som-level-low (1)) (som-level-high (5))", output)
        self.assertNotIn("som-explored", output)
        self.assertLess(output.index('(som-area-name ("B"))'), output.index('(som-area-name ("A"))'))
        empty = _record(self.journal, "listed_areas", {"areas": []})
        self.assertEqual(self.plan(empty).expressions, ("(*Player-account-Example now-has (som-area ((:seq))))",))

    def test_uninterpreted_area_ranges_are_partial_and_do_not_invent_levels(self):
        record = _record(self.journal, "listed_areas", {"areas": [{"name": "Immortal", "level_range": "IMP"}]})
        self.assertEqual(self.plan(record).status, "partial")
        self.assertIn("(som-level-low (nil))", self.text(record))

    def test_room_ids_not_names_define_identity_and_empty_exits_replace(self):
        first = _room_record(self.journal)
        second = _room_record(self.journal, _room("R2"))
        expected = seq([world_frame(self.adapter.player_name, "room", identifier, "Temple") for identifier in ("R1", "R2")])
        self.assertIn(expected, self.plan(second).expressions[-2] if "som-explored-room" in self.plan(second).expressions[-2] else self.text(second))
        self.assertIn("(som-room-exit ((:seq)))", self.text(second))
        self.assertEqual(self.plan(first).status, "mapped")

    def test_forward_exits_require_destination_observation_and_assessed_door_flags(self):
        edge = {"exit_id": "E1", "direction": "north", "destination_id": "R2", "requires_open": False, "requires_unlock": False}
        _room_record(self.journal, _room("R1", [edge]))
        destination = _room_record(self.journal, _room("R2"))
        output = self.text(destination)
        self.assertIn("(som-exit-to (" + world_frame(self.adapter.player_name, "room", "R2", "Temple") + "))", output)
        self.assertIn("(som-requires-open (f)) (som-requires-unlock (f))", output)
        self.assertEqual(output.count("(som-exit-to"), 1)
        self.assertNotIn("(som-exit-direction (south))", output)

    def test_unknown_door_requirements_cannot_become_routable(self):
        edge = {"exit_id": "E1", "direction": "north", "destination_id": "R2", "requires_open": None, "requires_unlock": None}
        _room_record(self.journal, _room("R1", [edge]))
        record = _room_record(self.journal, _room("R2"))
        self.assertEqual(self.plan(record).status, "partial")
        self.assertNotIn("som-exit-to", self.text(record))
        self.assertNotIn("som-requires-open", self.text(record))

    def test_changed_exit_flags_use_new_frames_and_inactive_exits_are_removed(self):
        edge = {"exit_id": "E1", "direction": "north", "requires_open": True, "requires_unlock": False}
        first = _room_record(self.journal, _room("R1", [edge]))
        second = _room_record(self.journal, _room("R1", [{**edge, "requires_open": None, "active": False}]))
        self.assertNotEqual(self.plan(first).expressions, self.plan(second).expressions)
        self.assertNotIn("Som-Room-Exit", self.text(second))
        self.assertIn("(som-room-exit ((:seq)))", self.text(second))

    def test_partial_look_does_not_declare_an_explored_room(self):
        record = _record(self.journal, "room", {"room": _room(), "complete": False})
        self.assertEqual(self.plan(record).status, "unsupported")
        self.assertEqual(self.plan(record).expressions, ())

    def test_duplicate_encounters_remain_historical_when_current_presence_is_empty(self):
        beings = [{"being_id": name, "name": "rat", "kind": "mobile", "room_id": "R1", "aggressive": None} for name in ("M1", "M2")]
        _room_record(self.journal, beings=beings)
        empty = _room_record(self.journal)
        output = self.text(empty)
        self.assertIn(seq(world_frame(self.adapter.player_name, "encounter", identifier, "rat") for identifier in ("M1", "M2")), output)
        self.assertIn("(som-reading ((:seq)))", output)
        self.assertNotIn("som-aggressive", output)

    def test_fresh_readings_require_matching_visit_freshness_and_use_new_frames(self):
        being = {"being_id": "M", "name": "rat", "kind": "mobile", "room_id": "R1", "aggressive": False}
        _room_record(self.journal, beings=[being])
        fresh = _record(self.journal, "consider", {"visit": _visit(fresh=["M"]), "beings": [being], "fresh_considers": {"M": "safe"}})
        stale = _record(self.journal, "consider", {"visit": _visit(), "beings": [being], "fresh_considers": {"M": "safe"}})
        self.assertIn("(som-fresh (t)) (som-outlook (safe))", self.text(fresh))
        self.assertNotIn("som-outlook", self.text(stale))
        self.assertIn("(som-fresh (f))", self.text(stale))
        self.assertNotEqual(frame(self.adapter.player_name, "reading", fresh.observation_id + ":M"), frame(self.adapter.player_name, "reading", stale.observation_id + ":M"))

    def test_who_class_and_race_prepare_a_train_view(self):
        cases = (("human", "Mag", "mage", "intelligence", "(:seq)"), ("elf", "War", "warrior", "strength", "(:seq intelligence dexterity)"), ("dwarf", "Cle", "cleric", "wisdom", "(:seq strength wisdom constitution)"), ("giant", "Thi", "thief", "dexterity", "(:seq strength constitution)"), ("Elf", "mage", "mage", "intelligence", "(:seq intelligence dexterity)"))
        for race, who_class, kind, primary, race_primary in cases:
            with self.subTest(race=race, who_class=who_class):
                record = _record(self.journal, "character", {"name": "Example", "race": race, "character_class": who_class, "self_character": True})
                output = self.text(record)
                class_subject = character_frame(self.adapter.player_name, "class")
                race_subject = character_frame(self.adapter.player_name, "race")
                self.assertEqual(self.plan(record).status, "mapped")
                self.assertIn(f"({class_subject} now-has (instance-of (Som-Class)) (som-class-name ({kind})))", output)
                self.assertIn(f"(som-race-name ({race.lower()})) (som-class-primary ({primary})) (som-race-primary ({race_primary}))", output)
                self.assertIn(f"(som-character-class ({class_subject})) (som-character-race ({race_subject}))", output)
                self.assertNotEqual(class_subject, character_frame("Player-other", "class"))

    def test_another_character_keeps_a_separate_class_and_race(self):
        record = _record(self.journal, "character", {"name": "Marcus", "race": "elf", "character_class": "War", "self_character": False, "level": 10, "title": "the wanderer", "flags": ""})
        output = self.text(record)
        bond = character_bond(self.adapter.player_name, "Marcus")
        class_subject = character_frame(self.adapter.player_name, "class", "Marcus")
        race_subject = character_frame(self.adapter.player_name, "race", "Marcus")
        self.assertEqual(self.plan(record).status, "mapped")
        self.assertIn(f"({bond} now-has (instance-of (Som-Social-Connection)) (som-bond-name ({km_string('Marcus')})) (som-character-class ({class_subject})) (som-character-race ({race_subject})))", output)
        self.assertIn("(som-class-name (warrior))", output)
        self.assertIn("(som-class-primary (strength))", output)
        self.assertNotIn(player_frame(self.adapter.player_name), output)
        self.assertNotEqual(class_subject, character_frame(self.adapter.player_name, "class"))
        immortal = _record(self.journal, "character", {"name": "Fizban", "race": "human", "character_class": "IMP", "self_character": False})
        immortal_text = self.text(immortal)
        self.assertEqual(self.plan(immortal).status, "mapped")
        self.assertIn(f"(instance-of (Som-Social-Connection)) (som-bond-name ({km_string('Fizban')}))", immortal_text)
        self.assertNotIn("som-class-name", immortal_text)
        self.assertNotIn("som-race-primary", immortal_text)

    def test_an_immortal_rank_or_missing_self_does_not_invent_a_primary(self):
        missing = _record(self.journal, "character", {"self_character": True})
        immortal = _record(self.journal, "character", {"name": "Example", "race": "human", "character_class": "IMP", "self_character": True})
        other = _record(self.journal, "character", {"name": "Example", "race": "bat", "character_class": "Mag", "self_character": True})
        self.assertEqual(self.plan(missing).status, "unsupported")
        self.assertIn("did not include the logged-in character", self.plan(missing).unmapped[0])
        self.assertIn("IMP", self.plan(immortal).unmapped[0])
        self.assertIn("bat", self.plan(other).unmapped[0])
        self.assertEqual(self.plan(missing).expressions, ())

    def test_who_asserts_a_new_character_and_leaves_a_known_character_unchanged(self):
        memory = WorkingMemory()
        memory.session.bootstrap.begin("Player-account-Example")
        observations = ObservationPipeline(memory, WorldKnowledge(), self_character="Example")
        observations.receive(["[1    human    Mag] Example the agent", "[10    elf    War] Marcus the wanderer", "Players found: 2"], "who", origin="bootstrap")
        journal = memory.session.evidence
        roster = next(record for record in journal.records if record.kind == "players")
        introduced = [record for record in journal.records if record.kind == "character"]
        example = next(record for record in introduced if record.payload["name"] == "Example")
        marcus = next(record for record in introduced if record.payload["name"] == "Marcus")
        self.assertFalse(roster.transferable)
        self.assertNotIn(roster.observation_id, memory.session.bootstrap.required_ids)
        self.assertEqual(example.payload["race"], "human")
        self.assertEqual(example.payload["character_class"], "Mag")
        self.assertEqual(example.payload["level"], 1)
        self.assertTrue(example.payload["self_character"])
        self.assertIn(example.observation_id, memory.session.bootstrap.required_ids)
        self.assertIn(marcus.observation_id, memory.session.bootstrap.required_ids)
        self.assertEqual(KmEvidenceAdapter(self.adapter.player_name).plan(example, journal).status, "mapped")
        self.assertNotIn(player_frame(self.adapter.player_name), "\n".join(KmEvidenceAdapter(self.adapter.player_name).plan(marcus, journal).expressions))
        observations.receive(["[2 human Mag] Example the agent", "[11 elf War] Marcus the wanderer", "Players found: 2"], "who", origin="bootstrap")
        self.assertEqual([record for record in journal.records if record.kind == "character"], introduced)
        gameplay = ObservationPipeline(WorkingMemory(), WorldKnowledge(), self_character="Example")
        gameplay.receive(["[10 elf War] Marcus the wanderer", "Players found: 1"], "who", origin="gameplay")
        gameplay_characters = [record for record in gameplay.memory.session.evidence.records if record.kind == "character"]
        self.assertEqual([record.payload["name"] for record in gameplay_characters], ["Marcus"])
        self.assertNotIn(gameplay_characters[0].observation_id, gameplay.memory.session.bootstrap.required_ids)
        absent = WorkingMemory()
        absent.session.bootstrap.begin()
        ObservationPipeline(absent, WorldKnowledge(), self_character="Example").receive(["[60 Human IMP] Example the wizard", "[1 human Mag] Marcus the wanderer", "Players found: 2"], "who", origin="bootstrap")
        absent_characters = [record for record in absent.session.evidence.records if record.kind == "character"]
        self.assertEqual([record.payload["name"] for record in absent_characters], ["Marcus"])
        self.assertIn(absent_characters[0].observation_id, absent.session.bootstrap.required_ids)
        self.assertFalse(any(record.payload.get("name") == "Example" and record.kind == "character" for record in absent.session.evidence.records))
        stored = WorldKnowledge()
        stored.remember_player(PlayerRecord(name="Example", level=1, race="human", character_class="Mag", self_character=True))
        stored_memory = WorkingMemory()
        stored_memory.session.bootstrap.begin()
        ObservationPipeline(stored_memory, stored, self_character="Example").receive(["[9 human Mag] Example the agent", "Players found: 1"], "who", origin="bootstrap")
        self.assertFalse(any(record.kind == "character" for record in stored_memory.session.evidence.records))
        linked = WorldKnowledge()
        linked.apply_situation(PlayerSituation.from_text("Player-account-Example", "(in-situation *Player-account-Example (*Player-account-Example has (som-character-class (*Kind)) (som-character-race (*Elf))))"))
        linked_memory = WorkingMemory()
        linked_memory.session.bootstrap.begin()
        ObservationPipeline(linked_memory, linked, self_character="Example").receive(["[4 elf War] Example the agent", "[3 human Cle] Friend the visitor", "Players found: 2"], "who", origin="bootstrap")
        linked_characters = [record for record in linked_memory.session.evidence.records if record.kind == "character"]
        self.assertEqual([record.payload["name"] for record in linked_characters], ["Friend"])
        self.assertIn("(som-class-primary (wisdom))", "\n".join(KmEvidenceAdapter(self.adapter.player_name).plan(linked_characters[0], linked_memory.session.evidence).expressions))
        backfill = WorldKnowledge()
        backfill.apply_situation(PlayerSituation.from_text("Player-account-Example", "(in-situation *Player-account-Example (*Player-account-Example has (som-bootstrap (t))))"))
        backfill.remember_player(PlayerRecord(name="Example", level=1, race="human", character_class="Mag", self_character=True))
        backfill_memory = WorkingMemory()
        backfill_memory.session.bootstrap.begin()
        ObservationPipeline(backfill_memory, backfill, self_character="Example").receive(["[1 human Mag] Example the agent", "Players found: 1"], "who", origin="bootstrap")
        self.assertEqual([record.payload["name"] for record in backfill_memory.session.evidence.records if record.kind == "character"], ["Example"])

    def test_players_are_explicitly_classified_and_unknown_kinds_not_licensed(self):
        record = _room_record(self.journal, beings=[{"being_id": "P", "name": "Other", "kind": "player", "room_id": "R1", "aggressive": True}, {"being_id": "U", "name": "unknown", "kind": "unknown"}])
        output = self.text(record)
        self.assertIn("(som-player (t))", output)
        self.assertIn("(som-aggressive (t))", output)
        self.assertEqual(self.plan(record).status, "partial")
        self.assertNotIn(world_frame(self.adapter.player_name, "encounter", "U", "unknown"), output)

    def test_unsupported_and_local_evidence_never_produces_fake_success(self):
        for kind in ("conversation", "players", "score"):
            record = _record(self.journal, kind, {})
            self.assertEqual(self.plan(record).status, "unsupported")
        local = self.journal.append("login", origin="bootstrap", lines=["Welcome."])
        self.assertEqual(self.plan(local).status, "local")
        self.assertEqual(self.plan(local).expressions, ())

    def test_malformed_prefix_does_not_contaminate_later_catalogs(self):
        broken = _record(self.journal, "listed_areas", {"areas": [{"name": "Bad", "level_range": "5-1"}]})
        self.assertEqual(self.plan(broken).status, "unsupported")
        good = _record(self.journal, "listed_areas", {"areas": [{"name": "Good"}]})
        self.assertNotIn(area_frame(self.adapter.player_name, "Bad"), self.text(good))

    def test_source_validation_rejects_model_output_attributed_to_unrelated_evidence(self):
        source = _record(self.journal, "players", {"players": []})
        model = _record(self.journal, "model_enrichment", {"applied": True, "commands": []}, command="categories", source="model", source_ids=[source.observation_id])
        with self.assertRaises(ValueError):
            self.plan(model)

    def test_pipeline_captures_confirmed_forward_edge_and_consider_context(self):
        memory = WorkingMemory()
        observations = ObservationPipeline(memory, WorldKnowledge())
        observations.receive(["Temple", "Obvious exits:", "North", "rat is here."], "look", origin="gameplay")
        origin = memory.session.room.room_id
        target = memory.current_beings()[0]
        memory.session.pending_action = PendingAction("consider rat", target_id=target.being_id)
        consider = observations.receive(["The perfect match!"], "consider rat", origin="gameplay")
        self.assertEqual(consider.payload["fresh_considers"], {target.being_id: "even"})
        memory.session.room.depart("north")
        destination = observations.receive(["Square", "Obvious exits:", "None."], "north", origin="gameplay")
        self.assertEqual(destination.payload["room_updates"][0]["room_id"], origin)
        self.assertEqual(destination.payload["room_updates"][0]["exit_records"][0]["destination_id"], memory.session.room.room_id)
        self.assertIn("Som-Mobile-Reading", "\n".join(self.adapter.plan(consider, memory.session.evidence).expressions))

    def test_confirmed_gear_empty_inventory_equipment_and_zero_purse_are_explicit(self):
        _room_record(self.journal)
        record = _record(self.journal, "gear_state", {"state_id": "S", "confirmed": True, "owned": [], "equipped": [], "coins": 0, "room_id": "R1", "level": 1})
        output = self.text(record)
        self.assertEqual(self.plan(record).status, "mapped")
        self.assertIn("(som-gear-owned ((:seq))) (som-gear-equipped ((:seq))) (som-gear-coins (0))", output)
        self.assertIn("(som-gear-confirmed (t))", output)

    def test_gear_identity_not_label_links_owned_equipped_and_source_pieces(self):
        _room_record(self.journal)
        pieces = [{"item_id": "ring1", "short": "a ring", "worn_slot": "finger", "slot_index": 1, "usable": True}, {"item_id": "ring2", "short": "a ring", "worn_slot": "finger", "slot_index": 2, "usable": False}]
        record = _record(self.journal, "gear_state", {"state_id": "S", "confirmed": True, "owned": pieces, "equipped": ["ring2"], "coins": 5, "room_id": "R1", "level": 3, "alignment_side": "good"})
        output = self.text(record)
        self.assertIn("(som-gear-usable (f))", output)
        self.assertIn("(som-gear-equipped ((:seq " + frame(self.adapter.player_name, "gear", "ring2") + ")))", output)
        self.assertNotEqual(frame(self.adapter.player_name, "gear", "ring1"), frame(self.adapter.player_name, "gear", "ring2"))

    def test_unconfirmed_model_or_inconsistent_gear_state_is_rejected(self):
        _room_record(self.journal)
        valid = {"state_id": "S", "confirmed": True, "owned": [], "equipped": [], "coins": 0, "room_id": "R1", "level": 1}
        for changes in ({"confirmed": False}, {"coins": None}, {"coins": True}, {"equipped": ["unowned"]}, {"room_id": "unvisited"}):
            record = _record(self.journal, "gear_state", {**valid, **changes})
            self.assertEqual(self.plan(record).status, "unsupported")
            self.assertEqual(self.plan(record).expressions, ())
        model = _record(self.journal, "gear_state", valid, source="model")
        self.assertEqual(self.plan(model).status, "unsupported")

    def test_gear_sources_preserve_unknown_flags_and_explicit_negative_flags(self):
        _room_record(self.journal)
        source = {"source_id": "offer", "kind": "room", "item": {"item_id": "club", "short": "a club"}, "room_id": "R1", "available": True, "permitted": False}
        record = _record(self.journal, "gear_sources", {"sources": [source]})
        output = self.text(record)
        self.assertIn("(som-gear-source-available (t)) (som-gear-source-permitted (f))", output)
        self.assertNotIn("som-gear-source-accessible", output)
        self.assertNotIn("som-gear-owned", output)
        empty = _record(self.journal, "gear_sources", {"sources": []})
        self.assertEqual(self.plan(empty).expressions, ("(*Player-account-Example now-has (som-known-gear-source ((:seq))))",))

    def test_mobile_opportunity_does_not_invent_loot_or_combat_model(self):
        _room_record(self.journal)
        source = {"source_id": "offer", "kind": "mobile", "holder_id": "bandit1", "item": {"item_id": "sword"}, "room_id": "R1", "available": True}
        record = _record(self.journal, "gear_sources", {"sources": [source]})
        output = self.text(record)
        self.assertIn(frame(self.adapter.player_name, "encounter", "bandit1"), output)
        self.assertNotIn("som-gear-source-loot-known", output)
        self.assertNotIn("som-gear-source-model-known", output)
        assessed = _record(self.journal, "gear_sources", {"sources": [{**source, "requires": [], "loot_known": True, "model_known": True, "assessed_level": 3, "risk": "cautious", "yields": ["sword"]}]})
        self.assertIn("(som-gear-source-requires ((:seq)))", self.text(assessed))
        self.assertEqual(self.plan(assessed).status, "mapped")

    def test_raw_room_items_are_not_automatically_gear_opportunities(self):
        record = _room_record(self.journal, {**_room(), "items": [{"name": "sign", "source": "description", "keyword_known": False}]})
        self.assertNotIn("Som-Gear", self.text(record))

    def test_restored_descriptions_are_captured_before_mutable_knowledge_changes(self):
        memory = WorkingMemory()
        knowledge = WorldKnowledge()
        memory.command_knowledge = knowledge.commands
        knowledge.remember_command("look", category="information", help_text="Old help.")
        observations = ObservationPipeline(memory, knowledge)
        record = observations.receive(["look"], "commands", origin="restore")
        knowledge.remember_command("look", help_text="New help.")
        plan = self.adapter.plan(record, memory.session.evidence)
        self.assertIn('(som-command-help ("Old help."))', "\n".join(plan.expressions))
        self.assertNotIn("New help.", "\n".join(plan.expressions))

    def test_gear_source_refresh_does_not_reuse_old_permission_or_access_flags(self):
        _room_record(self.journal)
        source = {"source_id": "offer", "kind": "room", "item": {"item_id": "club"}, "room_id": "R1"}
        first = _record(self.journal, "gear_sources", {"sources": [{**source, "available": True, "permitted": True, "accessible": True}]})
        second = _record(self.journal, "gear_sources", {"sources": [source]})
        self.assertIn("som-gear-source-permitted", self.text(first))
        self.assertNotIn("som-gear-source-permitted", self.text(second))
        self.assertNotIn(frame(self.adapter.player_name, "gear-source", first.observation_id + ":offer"), self.plan(second).expressions[-1])


if __name__ == "__main__":
    unittest.main()
