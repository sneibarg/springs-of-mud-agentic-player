import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.SessionItem import SessionItem
from som_agentic_player.memory.SessionRoom import SessionRoom
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.km.KmSyntax import frame
from som_agentic_player.observe.MemoryObservation import apply_room_observation
from som_agentic_player.observe.WorldReader import parse_room
from tests.test_knowledge_gameplay import _gear_engine


def _item(identifier, name="sword", **kwargs):
    return SessionItem(name, item_id=identifier, source="object", line=kwargs.pop("line", identifier + " lies here."), **kwargs)


def _observed(items):
    memory = WorkingMemory()
    room = memory.observe_room("Store", exits=[], beings=[], items=items)
    return memory, room


def _take_engine(items, *, target="sword-1", keyword="sword", other_sources=False):
    engine, client, player, responses = _gear_engine("take")
    memory = engine.memory
    session = memory.session
    room = memory.observe_room(session.room.name, room_id=session.room.room_id, exits=session.room.exits, beings=[], items=items)
    old = next(record for record in reversed(session.evidence.records) if record.kind == "gear_sources")
    source = old.payload["sources"][0]
    source.update(kind="room", item={**source["item"], "item_id": target, "keyword": keyword})
    source.pop("holder_id")
    source.pop("price")
    sources = [source]
    if other_sources:
        sources.append({**source, "source_id": "other-source", "item": {**source["item"], "item_id": "other"}})
    record = session.evidence.append("gear_sources", origin="gameplay", payload={"sources": sources}, transferable=True)
    player.answers = [value.replace(frame(player.name, "gear-source", old.observation_id + ":shop-1"), frame(player.name, "gear-source", record.observation_id + ":shop-1")).replace(frame(player.name, "gear", "sword-1"), frame(player.name, "gear", target)) for value in responses]
    return engine, client, room


class TestItemTargeting(unittest.TestCase):
    def test_numbered_pickup_selects_first_or_second_duplicate_by_identity(self):
        for target, expected in (("other", "get 1.sword"), ("sword-1", "get 2.sword")):
            with self.subTest(target=target):
                engine, client, room = _take_engine([_item("other"), _item("sword-1")], target=target, other_sources=True)
                client.on_send[expected] = ["You get a sword.", "<30hp 100m 100mv>"]
                self.assertEqual(engine.step(), expected)
                self.assertEqual(client.sent, [expected])
                self.assertEqual([item.item_id for item in room.items], ["other", "sword-1"])

    def test_ordinals_count_matching_aliases_and_prefixes_not_all_objects(self):
        memory, room = _observed([_item("ring", "ring", selector_keywords=["ring"]), _item("first", "shortsword", selector_keywords=["shortsword", "sword"]), _item("second", "longsword", selector_keywords=["longsword", "sword"])])
        self.assertEqual(room.item_selector("second", "SWORD"), "2.sword")
        self.assertEqual(room.item_selector("second", "sw"), "2.sw")
        self.assertEqual(room.item_selector("second", "long"), "1.long")

    def test_unknown_preceding_aliases_cannot_be_assumed_not_to_match(self):
        for earlier in (_item("unknown", "unknown", keyword_known=False), _item("blade", "blade")):
            engine, client, room = _take_engine([earlier, _item("sword-1")])
            self.assertEqual(engine.step(), "")
            self.assertEqual(client.sent, [])

    def test_unknown_objects_after_the_target_do_not_change_its_ordinal(self):
        memory, room = _observed([_item("target"), _item("unknown", "unknown", keyword_known=False)])
        self.assertEqual(room.item_selector("target", "sword"), "1.sword")

    def test_description_only_items_do_not_change_room_object_ordinals(self):
        memory, room = _observed([SessionItem("sword", source="description", item_id="mural"), _item("target")])
        self.assertEqual(room.item_selector("target", "sword"), "1.sword")
        self.assertEqual(room.item_selector("mural", "sword"), "")

    def test_missing_unknown_and_duplicate_target_ids_do_not_license_pickup(self):
        for items in ([_item("other")], [_item("sword-1", keyword_known=False)], [_item("sword-1"), _item("sword-1")]):
            engine, client, room = _take_engine(items)
            self.assertEqual(engine.step(), "")
            self.assertFalse(client.sent)

    def test_partial_presence_revoked_verb_and_stale_result_prevent_dispatch(self):
        for barrier in ("partial", "unavailable", "stale"):
            engine, client, room = _take_engine([_item("sword-1")])
            if barrier == "partial":
                engine.memory.session.room.presence_complete = False
            elif barrier == "unavailable":
                engine.memory.observe_commands(["look", "score"])
            else:
                engine.player.callback = lambda: setattr(engine.memory.session.room, "revision", engine.memory.session.room.revision + 1)
            self.assertEqual(engine.step(), "")
            self.assertFalse(client.sent)

    def test_enrichment_order_does_not_replace_observed_room_order(self):
        memory, room = _observed([_item("first"), _item("second")])
        revision = memory.session.room.revision
        self.assertTrue(memory.apply_room_items(room.room_id, revision, [{"name": "sword", "line": "second lies here.", "source": "object"}, {"name": "sword", "line": "first lies here.", "source": "object"}]))
        self.assertEqual([item.item_id for item in room.items], ["second", "first"])
        self.assertEqual(room.item_selector("second", "sword"), "2.sword")

    def test_model_only_objects_do_not_gain_a_server_observation_position(self):
        memory, room = _observed([_item("target")])
        self.assertTrue(memory.apply_room_items(room.room_id, memory.session.room.revision, [{"name": "sword", "line": "A model-only sword.", "source": "object"}]))
        imagined = next(item for item in room.items if item.line == "A model-only sword.")
        self.assertIsNone(imagined.observation_index)
        self.assertEqual(room.item_selector(imagined.item_id, "sword"), "")
        self.assertEqual(room.item_selector("target", "sword"), "1.sword")

    def test_identical_raw_lines_cannot_get_model_invented_ids_or_positions(self):
        memory = WorkingMemory()
        apply_room_observation(memory, parse_room(["Store", "Obvious exits:", "None.", "    A sword lies here.", "    A sword lies here."], []))
        room = memory.room_by_id(memory.session.room.room_id)
        before = [(item.item_id, item.observation_index) for item in room.items]
        memory.apply_room_items(room.room_id, memory.session.room.revision, [{"name": "sword", "line": "A sword lies here.", "source": "object"}, {"name": "sword", "line": "A sword lies here.", "source": "object"}])
        self.assertEqual([(item.item_id, item.observation_index) for item in room.items], before)
        self.assertTrue(all(not item.keyword_known for item in room.items))

    def test_later_server_order_replaces_enrichment_order_and_retains_known_aliases(self):
        memory, room = _observed([_item("first", "shortsword", selector_keywords=["sword", "shortsword"]), _item("second", "longsword", selector_keywords=["sword", "longsword"])])
        memory.observe_room("Store", items=[_item("new-second", "unknown", keyword_known=False, line="second lies here."), _item("new-first", "unknown", keyword_known=False, line="first lies here.")])
        self.assertEqual([item.item_id for item in room.items], ["second", "first"])
        self.assertEqual(room.item_selector("first", "sword"), "2.sword")
        self.assertEqual(room.item_selector("second", "sword"), "1.sword")

    def test_checkpoint_round_trip_preserves_positions_and_complete_aliases(self):
        memory, room = _observed([_item("first", selector_keywords=["sword"]), _item("second", selector_keywords=["sword"])])
        restored = WorkingMemory.from_json(json.loads(json.dumps(memory.to_review())))
        self.assertEqual(restored.room_by_id(room.room_id).item_selector("second", "sw"), "2.sw")
        restored.room_by_id(room.room_id).items[0].selector_keywords.append("blade")
        self.assertEqual(room.items[0].selector_keywords, ["sword"])
        self.assertEqual(SessionRoom.from_json({"name": "Old", "items": [{"name": "sword"}]}).item_selector("missing", "sword"), "")

    def test_invalid_keywords_and_positions_never_form_a_command(self):
        memory, room = _observed([_item("target", "allium")])
        self.assertEqual(room.item_selector("target", "all"), "1.all")
        for keyword in ("2.sword", "sword\nquit", "sword;quit", "", "two swords", None):
            self.assertEqual(room.item_selector("target", keyword), "")
        with self.assertRaises(ValueError):
            SessionItem("sword", observation_index=True)
        with self.assertRaises(ValueError):
            SessionItem("sword", selector_keywords=["two words"])
