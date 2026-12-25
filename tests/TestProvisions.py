import json
import os
import sys
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.bootstrap.BootstrapExchange import BootstrapExchange
from som_agentic_player.channel.CommandChannel import PromptFrame
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.knowledge import KnowledgeDecoders as decode
from som_agentic_player.knowledge import KnowledgeQuestions as question
from som_agentic_player.knowledge.InferenceCoordinator import InferenceCoordinator
from som_agentic_player.knowledge.ProvisionSupply import ProvisionSupply
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.km.KmSyntax import provision_frame
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.ProvisionSource import ProvisionSource
from som_agentic_player.memory.ProvisionState import ProvisionEntry, ProvisionState
from som_agentic_player.memory.SessionItem import SessionItem
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.observe.ObservationPipeline import ObservationPipeline
from som_agentic_player.observe.ProvisionReading import container_holds, equipment, inventory, shop_offers
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.session.RuntimeCheckpoint import RuntimeCheckpoint
from tests.test_gameplay_engine import _QueueClient, _channel, _SCORE
from tests.test_evidence_handoff import _bound

PROMPT = "<30hp 20m 100mv>"


def setup(commands=("look", "inventory", "eat", "drink", "fill", "cast", "score", "list", "buy")):
    memory, knowledge = WorkingMemory(), WorldKnowledge()
    pipeline = ObservationPipeline(memory, knowledge)
    memory.observe_commands(list(commands))
    pipeline.receive(["Market", "[Exits: north]"], "look", origin="gameplay", prompt=PROMPT)
    client = _QueueClient()
    engine = GameplayEngine(_channel(client), memory, knowledge, None)
    return memory, knowledge, pipeline, client, engine


def merchant(memory):
    being = memory.remember_npc("Baker", room_id=memory.session.room.room_id, room_name="Market")
    being.consider_mark, being.npc_type, being.attackable = "shopkeeper", "shopkeeper", False
    memory.session.room.occupant_ids.append(being.being_id)
    return being


def source_record(pipeline, rows, command="list"):
    raw = pipeline.memory.session.evidence.append("server_response", origin="gameplay", command=command, lines=["Observed supplies"], payload={"complete": True})
    return pipeline.provision_sources(rows, raw)


def empty_supply(knowledge):
    supply = ProvisionSupply((), (), (), (), (), (True, True, True))
    result = SimpleNamespace(status="empty", value=supply, request=SimpleNamespace(player_name="Player-A"))
    knowledge.provision_supply = lambda: result
    knowledge.is_current = lambda value: value is result


def place_item(memory, item):
    room = memory.room_by_id(memory.session.room.room_id)
    memory.remember_room(room.name, room_id=room.room_id, items=[item])
    return memory.room_by_id(room.room_id).items[0]


def typed_answers():
    return ["((:seq *Shop))", "((:seq *Food))", "((:seq *Water *Gap))", '((:seq (:args *Shop "Bakery" *Room nil (:seq "waterskin"))))', '((:seq (:args *Food "bread" *Shop)))', '((:seq (:args *Water "water" fill nil *Room "waterskin") (:args *Gap "mystery" nil nil nil nil)))', "((:seq *Shop))", "((:seq *Food))", "((:seq *Water))", "((:seq *Gap))"]


class TestProvisions(unittest.TestCase):
    def test_inventory_pages_counts_empty_partial_and_unknown_types(self):
        rows = inventory(["You are carrying:", "( 2) a loaf of bread", "     a waterskin"])
        self.assertEqual([(row.name, row.count, row.kind, row.aliases) for row in rows], [("a loaf of bread", 2, "", None), ("a waterskin", 1, "", None)])
        self.assertEqual(inventory(["You are carrying:", " Nothing."]), [])
        worn = equipment(["You are using:", "<worn about waist>    a waterskin", "<held>               a torch"])
        self.assertEqual([(row.slot, row.name, row.worn) for row in worn], [("worn about waist", "a waterskin", True), ("held", "a torch", True)])
        self.assertEqual(equipment(["You are using:", "Nothing."]), [])
        self.assertIsNone(equipment(["You are using:", "a waterskin"]))
        self.assertEqual(container_holds(["a leather bag holds", "     a loaf of bread", "( 2) a torch"]), [{"name": "a loaf of bread", "count": 1}, {"name": "a torch", "count": 2}])
        self.assertEqual(container_holds(["a leather bag holds", "     Nothing."]), [])
        self.assertEqual(container_holds(["It is closed."]), "It is closed.")
        for lines in (["You are carrying:"], ["You are carrying:", "Nothing.", "a sword"], ["You are blind."], ["You are carrying:", "You say 'bread'."]):
            self.assertIsNone(inventory(lines))

    def test_hungry_without_goal_checks_inventory_once_before_explore(self):
        memory, knowledge, pipeline, client, engine = setup(("look", "inventory", "north"))
        memory.session.explore.enabled = True
        client.on_send["inventory"] = ["You are carrying:", "Nothing.", PROMPT]
        pipeline.receive(["You are hungry."], "", origin="gameplay", prompt=PROMPT)
        self.assertEqual(engine.step(), "inventory")
        for _ in range(10):
            self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, ["inventory"])
        self.assertTrue(memory.session.provisions.hungry)
        self.assertTrue(memory.session.provisions.reason)

    def test_identify_then_eat_requires_server_type_and_satiated_feedback(self):
        memory, knowledge, pipeline, client, engine = setup()
        client.on_send.update({"inventory": ["You are carrying:", "a loaf of bread", PROMPT], "cast 'identify' bread": ["Object 'bread loaf' is type food, extra flags none.", PROMPT], "eat bread": ["You eat a loaf of bread.", "You are no longer hungry.", PROMPT]})
        pipeline.receive(["You are hungry."], "", origin="gameplay", prompt=PROMPT)
        self.assertEqual([engine.step() for _ in range(3)], ["inventory", "cast 'identify' bread", "eat bread"])
        self.assertIs(memory.session.provisions.hungry, False)
        self.assertEqual(engine.step(), "")
        self.assertFalse(any(record.transferable for record in memory.session.evidence.records if record.command in {"inventory", "cast 'identify' bread", "eat bread"}))

    def test_thirst_inspects_contents_before_drinking(self):
        memory, knowledge, pipeline, client, engine = setup()
        client.on_send.update({"inventory": ["You are carrying:", "a waterskin", PROMPT], "cast 'identify' waterskin": ["Object 'waterskin skin' is type drink_con, extra flags none.", "It holds clear-colored water.", PROMPT], "look in waterskin": ["It's about half-filled with a clear liquid.", PROMPT], "drink waterskin": ["You drink water from a waterskin.", "Your thirst is quenched.", PROMPT]})
        pipeline.receive(["You are thirsty."], "", origin="gameplay", prompt=PROMPT)
        self.assertEqual([engine.step() for _ in range(4)], ["inventory", "cast 'identify' waterskin", "look in waterskin", "drink waterskin"])
        self.assertIs(memory.session.provisions.thirsty, False)

    def test_pill_is_never_a_meal_and_failed_identify_does_not_loop(self):
        memory, knowledge, pipeline, client, engine = setup()
        client.on_send.update({"inventory": ["You are carrying:", "a pill", PROMPT], "cast 'identify' pill": ["Object 'pill' is type pill, extra flags none.", PROMPT]})
        pipeline.receive(["You are hungry."], "", origin="gameplay", prompt=PROMPT)
        self.assertEqual([engine.step() for _ in range(4)], ["inventory", "cast 'identify' pill", "", ""])
        self.assertFalse(any(command.startswith("eat") for command in client.sent))
        state = memory.session.provisions
        state.assessed.clear()
        client.on_send["cast 'identify' pill"] = ["You don't know any spells of that name.", PROMPT]
        state.attempts.clear()
        engine.step()
        for _ in range(10):
            engine.step()
        self.assertEqual(client.sent.count("cast 'identify' pill"), 2)

    def test_refused_consumption_stays_blocked_after_inventory_refresh(self):
        memory, knowledge, pipeline, client, engine = setup()
        client.on_send.update({"inventory": ["You are carrying:", "bread", PROMPT], "cast 'identify' bread": ["Object 'bread' is type food, extra flags none.", PROMPT], "eat bread": ["You are too full to eat more.", PROMPT]})
        pipeline.receive(["You are hungry."], "", origin="gameplay", prompt=PROMPT)
        for _ in range(15):
            engine.step()
        self.assertEqual(client.sent.count("eat bread"), 1)
        self.assertTrue(memory.session.provisions.hungry)

    def test_consume_success_without_satiated_checks_complete_score_locally(self):
        memory, knowledge, pipeline, client, engine = setup()
        client.on_send.update({"inventory": ["You are carrying:", "bread", PROMPT], "cast 'identify' bread": ["Object 'bread' is type food, extra flags none.", PROMPT], "eat bread": ["You eat bread.", PROMPT], "score": [*_SCORE, PROMPT]})
        pipeline.receive(["You are hungry."], "", origin="gameplay", prompt=PROMPT)
        for _ in range(3):
            engine.step()
        self.assertTrue(memory.session.provisions.hungry)
        self.assertEqual(engine.step(), "score")
        self.assertIs(memory.session.provisions.hungry, False)
        self.assertFalse(any(record.transferable for record in memory.session.evidence.records if record.command == "score"))

    def test_help_speech_and_partial_pages_cannot_create_or_clear_needs(self):
        memory, knowledge, pipeline, client, engine = setup()
        pipeline.receive(["You are hungry."], "help eat", origin="bootstrap", prompt=PROMPT)
        pipeline.receive(["Baker says 'You are thirsty.'"], "", origin="gameplay", prompt=PROMPT)
        self.assertIsNone(memory.session.provisions.hungry)
        self.assertIsNone(memory.session.provisions.thirsty)
        pipeline.feed(["You are hungry."], "", origin="gameplay", complete=False)
        self.assertIsNone(memory.session.provisions.hungry)
        pipeline.feed([], "", origin="gameplay", prompt=PROMPT)
        self.assertTrue(memory.session.provisions.hungry)
        pipeline.receive(["You are no longer hungry."], "help eat", origin="bootstrap", prompt=PROMPT)
        self.assertTrue(memory.session.provisions.hungry)

    def test_promptless_bootstrap_notices_latch_without_review_or_satisfying_reply(self):
        memory, knowledge, pipeline, client, engine = setup()
        exchange = BootstrapExchange(engine.channel, pipeline)
        before = len(memory.session.evidence.records)
        exchange._unsolicited(PromptFrame(("You are hungry.", "You are thirsty."), False, ""))
        self.assertTrue(memory.session.provisions.hungry)
        self.assertTrue(memory.session.provisions.thirsty)
        self.assertFalse(exchange._accepts("commands", ["You are hungry."]))
        self.assertFalse(any(record.transferable for record in memory.session.evidence.records[before:]))
        self.assertFalse(memory.session.evidence.review.active_ids())

    def test_combined_or_unknown_preceding_aliases_cannot_create_ordinals(self):
        state = ProvisionState.from_json({"inventory_status": "complete", "inventory": [{"name": "a box"}, {"name": "bread", "aliases": ["bread"], "kind": "food"}]})
        self.assertEqual(state.selector(1), "")
        state.inventory[0].aliases = ["box"]
        self.assertEqual(state.selector(1), "bread")
        state.inventory[1].count = 2
        self.assertEqual(state.selector(1), "")

    def test_combat_and_missing_available_verbs_prevent_provision_actions(self):
        memory, knowledge, pipeline, client, engine = setup(("inventory",))
        memory.session.provisions.need("hungry", True, "notice")
        memory.session.combat.fighting = True
        self.assertEqual(engine.step(), "")
        memory.session.combat.fighting = False
        memory.session.clear_command_availability()
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])

    def test_interrupted_inventory_is_not_resent(self):
        memory, knowledge, pipeline, client, engine = setup()
        memory.session.provisions.need("hungry", True, "notice")
        memory.session.pending_action = PendingAction("inventory")
        pipeline.feed(["You are carrying:"], "inventory", origin="gameplay", complete=False)
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])

    def test_changed_need_at_dispatch_rejects_local_proposal(self):
        memory, knowledge, pipeline, client, engine = setup()
        memory.session.provisions.need("hungry", True, "notice")
        original = engine.provisions.choose
        def changed():
            proposal = original()
            memory.session.provisions.need("thirsty", True, "later")
            return proposal
        engine.provisions.choose = changed
        self.assertEqual(engine.step(), "")
        self.assertFalse(client.sent)

    def test_checkpoint_roundtrip_and_legacy_defaults(self):
        state = ProvisionState.from_json({"hungry": True, "inventory_status": "complete", "inventory": [{"name": "bread", "kind": "food", "aliases": ["bread"]}], "assessed": {"bread": {"kind": "food", "aliases": ["bread"], "nonempty": None}}})
        session = PlaySession(provisions=state)
        self.assertEqual(PlaySession.from_json(json.loads(json.dumps(session.to_review()))).provisions, state)
        self.assertIsNone(PlaySession.from_json({}).provisions.hungry)
        self.assertEqual(PlaySession.from_json({}).provisions.equipped_status, "unknown")
        self.assertEqual(PlaySession.from_json({}).provisions.fountains, [])
        for data in ({"hungry": "true"}, {"revision": -1}, {"inventory": [{"name": "x", "count": 0}]}, {"inventory_status": "trusted"}):
            with self.assertRaises(ValueError):
                ProvisionState.from_json(data)

    def test_restore_keeps_provenance_but_starts_unknown_live_needs_and_inventory(self):
        memory, account, agent, player, binding = _bound()
        memory.session.provisions.need("hungry", True, "notice")
        memory.session.provisions.inventory_status = "complete"
        memory.session.pending_action = PendingAction("buy bread")
        memory.session.evidence.append("server_response", origin="gameplay", lines=["You are hungry."])
        restored, _ = RuntimeCheckpoint.capture(agent, memory).restore()
        self.assertIsNone(restored.session.provisions.hungry)
        self.assertEqual(restored.session.provisions.inventory_status, "unknown")
        self.assertEqual(restored.prior_sessions[-1].pending_action.command, "buy bread")
        self.assertTrue(restored.prior_sessions[-1].provisions.hungry)

    def test_provision_state_changes_invalidate_inference_fingerprint(self):
        memory, knowledge, pipeline, client, engine = setup()
        coordinator = InferenceCoordinator(memory, knowledge, inputs=lambda: {})
        before = coordinator._hashes()
        memory.session.provisions.need("thirsty", True, "notice")
        self.assertNotEqual(before, coordinator._hashes())

    def test_shop_listing_records_location_without_inventing_food_types(self):
        memory, knowledge, pipeline, client, engine = setup()
        merchant(memory)
        pipeline.receive(["Market", "[Exits: north]", "Baker is here."], "look", origin="gameplay", prompt=PROMPT)
        holder = memory.current_beings()[0]
        holder.consider_mark, holder.npc_type = "shopkeeper", "shopkeeper"
        pipeline.receive(["[Lv Price Qty] Item", "[ 0    12 -- ] a loaf of bread"], "list", origin="gameplay", prompt=PROMPT)
        records = [record for record in memory.session.evidence.records if record.kind == "provision_sources"]
        self.assertEqual(len(records), 1)
        self.assertEqual([row["kind"] for row in records[0].payload["sources"]], ["shop"])
        self.assertEqual(records[0].payload["sources"][0]["room_id"], memory.session.room.room_id)
        self.assertEqual(shop_offers(["[Lv Price Qty] Item", "[ 0    12 -- ] bread"])[0]["price"], 12)
        self.assertIsNone(shop_offers(["[Lv Price Qty] Item", "unreadable"]))

    def test_source_mapping_is_stable_scoped_and_preserves_unrelated_remote_indexes(self):
        memory, knowledge, pipeline, client, engine = setup()
        room = memory.session.room.room_id
        sources = [ProvisionSource("bakery", "shop", "Bakery", room_id=room, vessels=("waterskin",)), ProvisionSource("bread", "food", "bread", shop_id="bakery"), ProvisionSource("water", "drink", "water", room_id=room, means="fill", vessel="waterskin")]
        record = source_record(pipeline, sources)
        journal = memory.session.evidence
        plan = KmEvidenceAdapter("Player-A").plan(record, journal)
        self.assertEqual(plan.status, "mapped")
        self.assertEqual(plan, KmEvidenceAdapter("Player-A").plan(record, journal))
        self.assertNotEqual(provision_frame("Player-A", "shop", "bakery"), provision_frame("Player-B", "shop", "bakery"))
        text = " ".join(plan.expressions)
        self.assertIn("Som-Food-Source", text)
        self.assertIn("Som-Drink-Source", text)
        self.assertIn(WorldFrameNames.from_memory("Player-A", memory).room(room), text)
        self.assertIn("?old", text)
        self.assertIn("som-known-food", text)
        source_record(pipeline, [replace(sources[0], name="Renamed bakery")])
        self.assertEqual(plan, KmEvidenceAdapter("Player-A").plan(record, journal))

    def test_malformed_model_or_unattributed_sources_do_not_publish_partial_forms(self):
        memory, knowledge, pipeline, client, engine = setup()
        journal = memory.session.evidence
        good = source_record(pipeline, [ProvisionSource("bakery", "shop", "Bakery", room_id=memory.session.room.room_id)])
        adapter = KmEvidenceAdapter("Player-A")
        valid = adapter.plan(good, journal)
        for source, payload, links in (("model", good.payload, good.source_ids), ("server", {"sources": [{"source_id": "bad", "kind": "shop", "name": "bad", "room_id": "unobserved"}]}, good.source_ids), ("server", good.payload, ())):
            record = journal.append("provision_sources", origin="gameplay", source=source, payload=payload, source_ids=links, transferable=True)
            plan = adapter.plan(record, journal)
            self.assertEqual(plan.status, "unsupported")
            self.assertFalse(plan.expressions)
        self.assertEqual(valid, adapter.plan(good, journal))

    def test_typed_supply_preserves_order_gaps_and_nil_empty_distinctions(self):
        status, supply = decode.provisions(typed_answers())
        self.assertEqual(status, "value")
        self.assertEqual(supply.food, ("*Food",))
        self.assertEqual(supply.drink, ("*Water",))
        self.assertEqual(supply.needs_evidence, ("*Gap",))
        self.assertEqual(supply.sources[0].vessels, ("waterskin",))
        self.assertEqual(decode.provisions(["nil"] * 6 + ["((:seq))"] * 4)[0], "empty")
        self.assertFalse(any(decode.provisions(["nil"] * 6 + ["((:seq))"] * 4)[1].indexes_present))
        self.assertEqual(decode.provisions(["((:seq))"] * 10)[1].indexes_present, (True, True, True))
        self.assertEqual(decode.provisions(typed_answers()[:6] + ["nil"] * 4), ("nil", None))
        foreign = typed_answers()
        foreign[7] = "((:seq *Foreign))"
        with self.assertRaises(ValueError):
            decode.provisions(foreign)

    def test_query_uses_new_provision_view_per_request(self):
        a = question.provisions(InferenceRequest.create("provisions", player_name="Player-A", session_id="test"))
        b = question.provisions(InferenceRequest.create("provisions", player_name="Player-A", session_id="test"))
        self.assertNotEqual(a.expressions()[0], b.expressions()[0])
        self.assertIn("Som-Provision-View", a.expressions()[0])
        self.assertEqual(a.query_start, 1)

    def test_list_purchase_and_identify_learn_food_and_vessel_sources(self):
        for kind, name, selector, extra in (("food", "a loaf of bread", "bread", []), ("drink_con", "a waterskin", "waterskin", ["It holds clear-colored water."])):
            with self.subTest(kind=kind):
                memory, knowledge, pipeline, client, engine = setup()
                merchant(memory)
                pipeline.receive(["Market", "[Exits: north]", "Baker is here."], "look", origin="gameplay", prompt=PROMPT)
                pipeline.receive(["[Lv Price Qty] Item", f"[ 0    12 -- ] {name}"], "list", origin="gameplay", prompt=PROMPT)
                pipeline.receive([f"You buy {name} for 12 silver."], "buy " + selector, origin="gameplay", prompt=PROMPT)
                pipeline.receive(["You are carrying:", name], "inventory", origin="gameplay", prompt=PROMPT)
                pipeline.receive([f"Object '{selector}' is type {kind}, extra flags none.", *extra], "cast 'identify' " + selector, origin="gameplay", prompt=PROMPT)
                if kind != "food":
                    self.assertFalse(any(row["kind"] == "drink" for record in memory.session.evidence.records if record.kind == "provision_sources" for row in record.payload["sources"]))
                    pipeline.receive(["It's about half-filled with a clear liquid."], "look in " + selector, origin="gameplay", prompt=PROMPT)
                rows = [row for record in memory.session.evidence.records if record.kind == "provision_sources" for row in record.payload["sources"]]
                self.assertIn("food" if kind == "food" else "drink", [row["kind"] for row in rows])
                adapter = KmEvidenceAdapter("Player-A")
                plans = [adapter.plan(record, memory.session.evidence) for record in memory.session.evidence.records if record.kind == "provision_sources"]
                self.assertTrue(all(plan.status == "mapped" for plan in plans), plans)
                if kind != "food":
                    self.assertTrue(any("waterskin" in (row.get("vessels") or ()) for row in rows if row["kind"] == "shop"))

    def test_identify_cannot_bind_purchase_to_multiple_unidentified_roots(self):
        memory, knowledge, pipeline, client, engine = setup()
        merchant(memory)
        pipeline.receive(["You buy bread for 10 silver."], "buy bread", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["You are carrying:", "bread", "a box"], "inventory", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["Object 'bread' is type food, extra flags none."], "cast 'identify' bread", origin="gameplay", prompt=PROMPT)
        self.assertFalse(any(row["kind"] == "food" for record in memory.session.evidence.records if record.kind == "provision_sources" for row in record.payload["sources"]))

    def test_successful_default_fill_learns_fountain_room_but_explicit_container_does_not(self):
        for command in ("fill waterskin", "fill waterskin bottle"):
            memory, knowledge, pipeline, client, engine = setup()
            pipeline.receive(["You are carrying:", "a waterskin"], "inventory", origin="gameplay", prompt=PROMPT)
            pipeline.receive(["Object 'waterskin' is type drink_con, extra flags none."], "cast 'identify' waterskin", origin="gameplay", prompt=PROMPT)
            pipeline.receive(["You fill a waterskin with water from a fountain."], command, origin="gameplay", prompt=PROMPT)
            rows = [row for record in memory.session.evidence.records if record.kind == "provision_sources" for row in record.payload["sources"]]
            self.assertEqual(bool(rows), command == "fill waterskin")
            if rows:
                self.assertEqual((rows[0]["room_id"], rows[0]["means"], rows[0]["vessel"]), (memory.session.room.room_id, "fill", "waterskin"))
            self.assertEqual(memory.session.provisions.fountains, [])

    def test_buy_requires_current_listing_money_reserve_and_unique_offering(self):
        memory, knowledge, pipeline, client, engine = setup()
        holder = merchant(memory)
        state = memory.session.provisions
        state.need("hungry", True, "notice")
        state.inventory_status = "complete"
        names = WorldFrameNames.from_memory("Player-A", memory)
        supply = ProvisionSupply((ProvisionSource("*Shop", "shop", "Bakery", room_id=names.room(memory.session.room.room_id)), ProvisionSource("*Food", "food", "bread", shop_id="*Shop")), ("*Shop",), ("*Food",), (), (), (True, True, True))
        result = SimpleNamespace(status="value", value=supply, request=SimpleNamespace(player_name="Player-A"))
        knowledge.provision_supply = lambda: result
        knowledge.is_current = lambda value: value is result
        self.assertEqual(engine.provisions.choose().command, "list")
        pipeline.receive(["[Lv Price Qty] Item", "[ 0    12 -- ] bread"], "list", origin="gameplay", prompt=PROMPT)
        self.assertEqual(engine.provisions.choose().command, "score")
        state.coins = 20
        memory.session.intent.reserve = 10
        self.assertEqual(engine.provisions.choose().command, "")
        memory.session.intent.reserve = 8
        proposal = engine.provisions.choose()
        self.assertEqual(proposal.command, "buy bread")
        self.assertEqual(proposal.conclusions, (result,))
        state.offers.append({"name": "another bread", "price": 1, "level": 0, "quantity": 1})
        self.assertEqual(engine.provisions.choose().command, "")
        memory.session.room.occupant_ids.clear()
        self.assertEqual(engine.provisions.choose().command, "")

    def test_known_fill_requires_carried_vessel_and_does_not_hijack_travel_intent(self):
        memory, knowledge, pipeline, client, engine = setup()
        state = memory.session.provisions
        state.need("thirsty", True, "notice")
        pipeline.receive(["You are carrying:", "a waterskin"], "inventory", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["Object 'waterskin' is type drink_con, extra flags none."], "cast 'identify' waterskin", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["It is empty."], "look in waterskin", origin="gameplay", prompt=PROMPT)
        names = WorldFrameNames.from_memory("Player-A", memory)
        supply = ProvisionSupply((ProvisionSource("*Water", "drink", "water", means="fill", room_id=names.room(memory.session.room.room_id), vessel="waterskin"),), (), (), ("*Water",), (), (True, True, True))
        result = SimpleNamespace(status="value", value=supply, request=SimpleNamespace(player_name="Player-A"))
        knowledge.provision_supply = lambda: result
        knowledge.is_current = lambda value: value is result
        memory.session.intent.destination_id = "queued destination"
        self.assertEqual(engine.provisions.choose().command, "fill waterskin")
        self.assertEqual(memory.session.intent.destination_id, "queued destination")
        state.assessed.clear()
        memory.session.observe_commands(["inventory", "fill"])
        self.assertEqual(engine.provisions.choose().command, "")

    def test_shop_refresh_and_historical_prefix_retain_other_source_locations(self):
        memory, knowledge, pipeline, client, engine = setup()
        room = memory.session.room.room_id
        old = source_record(pipeline, [ProvisionSource("a", "shop", "A", room_id=room, vessels=("skin",)), ProvisionSource("bread", "food", "bread", shop_id="a")])
        journal = memory.session.evidence
        adapter = KmEvidenceAdapter("Player-A")
        adapter.plan(old, journal)
        fresh = source_record(pipeline, [ProvisionSource("a", "shop", "A", room_id=room), ProvisionSource("b", "shop", "B", room_id=room)])
        forms = " ".join(adapter.plan(fresh, journal).expressions)
        self.assertNotIn("som-shop-vessel", forms)
        self.assertIn(provision_frame("Player-A", "food", "bread"), forms)
        current = PlaySession().evidence
        raw = current.append("server_response", origin="gameplay", command="list", payload={"complete": True})
        row = ProvisionSource("b", "shop", "B", room_id=room).to_review()
        record = current.append("provision_sources", origin="gameplay", source_ids=(raw.observation_id,), payload={"sources": [row]}, transferable=True)
        replay = KmEvidenceAdapter("Player-A", history=(journal,)).plan(record, current)
        self.assertEqual(replay.status, "mapped")
        self.assertIn(provision_frame("Player-A", "food", "bread"), " ".join(replay.expressions))

    def test_no_progress_use_is_bounded_across_inventory_refreshes(self):
        memory, knowledge, pipeline, client, engine = setup(("look", "inventory", "cast", "eat", "score"))
        state = memory.session.provisions
        state.need("hungry", True, "notice")
        state.need("thirsty", False, "notice")
        score = [*_SCORE[:-1], "You are hungry."]
        client.on_send.update({"inventory": ["You are carrying:", "bread", PROMPT], "cast 'identify' bread": ["Object 'bread' is type food, extra flags none.", PROMPT], "eat bread": ["You eat bread.", PROMPT], "score": [*score, PROMPT]})
        for _ in range(30):
            engine.step()
        self.assertEqual(client.sent.count("eat bread"), 3)
        self.assertTrue(state.hungry)

    def test_failed_source_queries_back_off_until_new_inputs_or_deadline(self):
        memory, knowledge, pipeline, client, engine = setup(("inventory",))
        state = memory.session.provisions
        state.need("hungry", True, "notice")
        state.inventory_status = "complete"
        now = [0.0]
        engine.provisions.clock = lambda: now[0]
        knowledge.provision_supply = Mock(return_value=SimpleNamespace(status="failed", value=None))
        for _ in range(20):
            engine.provisions.choose()
        self.assertEqual(knowledge.provision_supply.call_count, 1)
        now[0] = 5.0
        engine.provisions.choose()
        self.assertEqual(knowledge.provision_supply.call_count, 2)
        state.need("thirsty", True, "fresh notice")
        engine.provisions.choose()
        self.assertEqual(knowledge.provision_supply.call_count, 3)

    def test_equipped_vessel_is_drunk_in_place_when_its_contents_are_known(self):
        memory, knowledge, pipeline, client, engine = setup()
        state = memory.session.provisions
        state.need("thirsty", True, "notice")
        pipeline.receive(["You are carrying:", "a waterskin"], "inventory", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["Object 'waterskin skin' is type drink_con, extra flags none.", "It holds clear-colored water."], "cast 'identify' waterskin", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["It's about half-filled with a clear liquid."], "look in waterskin", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["You wear a waterskin on your waist."], "wear waterskin", origin="gameplay", prompt=PROMPT)
        self.assertEqual(state.inventory_status, "unknown")
        self.assertIs(state.assessed["waterskin"]["nonempty"], True)
        pipeline.receive(["You are carrying:", "Nothing."], "inventory", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["You are using:", "<worn about waist>    a waterskin"], "equipment", origin="gameplay", prompt=PROMPT)
        self.assertEqual([(row.slot, row.name, row.kind, row.nonempty) for row in state.equipped], [("worn about waist", "a waterskin", "vessel", True)])
        self.assertEqual(engine.provisions.choose().command, "drink waterskin")
        self.assertFalse(any(command.startswith("remove") or "identify" in command for command in [engine.provisions.choose().command]))

    def test_unknown_worn_rows_and_closed_or_nested_containers_are_reported_without_retrieval(self):
        memory, knowledge, pipeline, client, engine = setup()
        state = memory.session.provisions
        state.need("hungry", True, "notice")
        pipeline.receive(["You are carrying:", "a leather bag"], "inventory", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["Object 'bag leather' is type container, extra flags none.", "Capacity: 50."], "cast 'identify' bag", origin="gameplay", prompt=PROMPT)
        self.assertEqual(state.assessed["bag"]["kind"], "container")
        self.assertEqual(engine.provisions.choose().command, "look in bag")
        pipeline.receive(["a leather bag holds", "     a loaf of bread"], "look in bag", origin="gameplay", prompt=PROMPT)
        self.assertEqual(state.assessed["bag"]["contents"], [{"name": "a loaf of bread", "count": 1}])
        pipeline.receive(["You are using:", "<held>               a waterskin"], "equipment", origin="gameplay", prompt=PROMPT)
        empty_supply(knowledge)
        proposal = engine.provisions.choose()
        self.assertEqual(proposal.command, "")
        self.assertIn("retrieval is not attempted", state.reason)
        self.assertNotIn("get", proposal.command)
        state.assessed.clear()
        pipeline.receive(["Object 'bag leather' is type container, extra flags none."], "cast 'identify' bag", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["It is closed."], "look in bag", origin="gameplay", prompt=PROMPT)
        self.assertTrue(state.assessed["bag"]["closed"])
        self.assertNotIn("contents", state.assessed["bag"])
        self.assertNotEqual(engine.provisions.choose().command, "get bread")

    def test_unclassified_equipment_is_not_an_identify_or_drink_target(self):
        memory, knowledge, pipeline, client, engine = setup()
        state = memory.session.provisions
        state.need("thirsty", True, "notice")
        state.inventory_status = "complete"
        state.equipped_status = "complete"
        state.equipped = [ProvisionEntry("a waterskin", slot="held", worn=True)]
        empty_supply(knowledge)
        proposal = engine.provisions.choose()
        self.assertEqual(proposal.command, "")
        self.assertIn("a waterskin", state.reason)
        self.assertNotIn("identify", proposal.command)
        self.assertNotIn("drink", proposal.command)

    def test_explicit_fountain_drink_is_remembered_and_reused_without_a_vessel(self):
        memory, knowledge, pipeline, client, engine = setup()
        state = memory.session.provisions
        prose = SessionItem("A fountain of water flows here.", line="A fountain of water flows here.", source="object", keyword_known=False)
        place_item(memory, prose)
        state.need("thirsty", True, "notice")
        state.inventory_status = "complete"
        state.equipped_status = "complete"
        empty_supply(knowledge)
        self.assertEqual(engine.provisions.choose().command, "")
        self.assertEqual(state.fountains, [])
        pipeline.receive(["You drink water from a fountain."], "drink fountain", origin="gameplay", prompt=PROMPT)
        self.assertEqual([(row["selector"], row["item_id"]) for row in state.fountains], [("fountain", "")])
        self.assertFalse(any(record.kind == "provision_sources" for record in memory.session.evidence.records))
        state.task.clear()
        state.inventory_status = "complete"
        state.inventory = []
        state.equipped_status = "complete"
        state.equipped = []
        state.need("thirsty", True, "notice")
        self.assertEqual(engine.provisions.choose().command, "drink fountain")

    def test_a_fountain_selector_binds_to_known_keywords_and_stops_when_that_object_is_gone(self):
        memory, knowledge, pipeline, client, engine = setup()
        state = memory.session.provisions
        stored = place_item(memory, SessionItem("fountain water", line="A fountain of water flows here.", source="object", keyword_known=False, selector_keywords=["fountain", "water"]))
        pipeline.receive(["You drink water from a fountain."], "drink fountain", origin="gameplay", prompt=PROMPT)
        self.assertEqual(state.fountains[0]["item_id"], stored.item_id)
        self.assertEqual(state.fountains[0]["selector"], "fountain")
        place_item(memory, SessionItem("A sword lies here.", line="A sword lies here.", source="object", keyword_known=False))
        state.task.clear()
        state.inventory_status = "complete"
        state.inventory = []
        state.equipped_status = "complete"
        state.need("thirsty", True, "notice")
        self.assertEqual(engine.provisions._fountain_selector(), "")
        self.assertNotEqual(engine.provisions.choose().command, "drink fountain")

    def test_container_and_fountain_records_round_trip_and_legacy_checkpoints_still_load(self):
        state = ProvisionState(inventory_status="complete", equipped_status="complete", equipped=[ProvisionEntry("a waterskin", slot="held", worn=True, kind="vessel", aliases=["waterskin"], nonempty=True, liquid="water")], fountains=[{"room_id": "Room-1", "selector": "fountain", "item_id": "", "source_id": "obs"}], assessed={"bag": {"kind": "container", "aliases": ["bag"], "nonempty": None, "contents": [{"name": "a loaf of bread", "count": 1}]}})
        self.assertEqual(ProvisionState.from_json(json.loads(json.dumps(state.to_review()))), state)
        self.assertEqual(PlaySession.from_json({}).provisions.equipped, [])
