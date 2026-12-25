import os
import sys
import unittest
from dataclasses import asdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.knowledge import KnowledgeDecoders as decode
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.km.KmSyntax import frame
from som_agentic_player.knowledge.KnowledgeResult import KnowledgeResult
from som_agentic_player.knowledge.LevelGoal import LevelGoal
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from tests.test_gameplay_engine import _QueueClient, _channel, _engine, _LOOK, _SCORE
from tests.test_knowledge_view import _Player


def _answers(*values):
    return [KmAnswer(True, value) for value in values]


def _route_engine():
    client = _QueueClient()
    player = _Player()
    engine = _engine(client, None, player=player)
    engine.observations.receive(_LOOK, "look", origin="gameplay")
    engine.observations.receive(_SCORE, "score", origin="gameplay")
    memory = engine.memory
    destination = memory.remember_room("Cellar", exits=[])
    room = memory.room_by_id(memory.session.room.room_id)
    edge = room.exit_records[0]
    edge.destination_id = destination.room_id
    edge.requires_open = False
    edge.requires_unlock = False
    record = memory.session.evidence.append("room", origin="gameplay", payload={"complete": True, "room": room.to_review()}, transferable=True)
    reference = frame(player.name, "exit", record.observation_id + ":" + edge.exit_id)
    far = frame(player.name, "room", destination.room_id)
    engine.travel_to(destination.room_id)
    return engine, client, player, edge, reference, far


def _route_answers(reference, far, danger="(:seq)", flags="f f"):
    return [f"((:seq {reference}))", f"((:seq (:args {reference} north {far} {flags})))", "((:seq))", "((:seq))", f"((:seq {reference}))", f"({danger})" if danger != "nil" else "nil"]


def _gear_engine(kind="equip"):
    engine, client, player, edge, reference, far = _route_engine()
    engine.memory.session.intent.destination_id = ""
    engine.memory.observe_commands(["look", "score", "wear", "buy", "get"])
    session = engine.memory.session
    piece = {"item_id": "sword-1", "keyword": "sword", "usable": True, "worn_slot": "wield"}
    owned = [piece] if kind == "equip" else []
    session.evidence.append("gear_state", origin="gameplay", payload={"state_id": "state-1", "confirmed": True, "owned": owned, "equipped": [], "coins": 10, "room_id": session.room.room_id, "level": 1}, transferable=True)
    holder = engine.memory.current_beings()[0]
    source = {"source_id": "shop-1", "kind": "shop", "item": piece, "room_id": session.room.room_id, "holder_id": holder.being_id, "price": 5, "available": True, "accessible": True, "permitted": True}
    record = session.evidence.append("gear_sources", origin="gameplay", payload={"sources": [source]}, transferable=True)
    source_frame = frame(player.name, "gear-source", record.observation_id + ":shop-1")
    item_frame = frame(player.name, "gear", piece["item_id"])
    responses = ["(planned)", "((:seq *GearStep))", f"((:seq (:args *GearStep {kind} {item_frame} {source_frame} (:seq) 5)))", "(*GearStep)", "(5)", "(*Projected)"]
    engine.recover_gear([piece["item_id"]], reserve=3)
    return engine, client, player, responses


class TestKnowledgeGameplay(unittest.TestCase):
    def test_known_route_sends_one_edge_and_keeps_observed_identity(self):
        engine, client, player, edge, reference, far = _route_engine()
        player.answers = _route_answers(reference, far)
        client.on_send["north"] = ["Cellar", "A dark cellar.", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        origin = engine.memory.session.room.room_id
        expected = edge.destination_id
        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["north"])
        self.assertNotEqual(engine.memory.session.room.room_id, origin)
        self.assertNotEqual(engine.memory.session.room.room_id, expected)
        self.assertIsNone(engine.memory.session.pending_action)

    def test_refused_move_folds_door_and_blocks_same_command_before_retry(self):
        engine, client, player, edge, reference, far = _route_engine()
        player.answers = _route_answers(reference, far)
        client.on_send["north"] = ["The gate is locked.", "<30hp 100m 100mv>"]
        origin = engine.memory.session.room.room_id
        self.assertEqual(engine.step(), "north")
        self.assertTrue(engine.memory.session.room.current)
        self.assertEqual(engine.memory.session.room.room_id, origin)
        self.assertTrue(edge.requires_unlock)
        self.assertEqual(engine._accepted("north"), "")
        self.assertTrue(any(record.kind == "action_feedback" for record in engine.memory.session.evidence.records))

    def test_unknown_danger_or_known_wanderer_does_not_license_route(self):
        for danger in ("nil", "(:seq *Wolf)"):
            with self.subTest(danger=danger):
                engine, client, player, edge, reference, far = _route_engine()
                player.answers = _route_answers(reference, far, danger)
                self.assertEqual(engine.step(), "")
                self.assertFalse(client.sent)

    def test_unknown_door_flags_do_not_license_route(self):
        engine, client, player, edge, reference, far = _route_engine()
        edge.requires_open = None
        player.answers = _route_answers(reference, far, flags="nil f")
        self.assertEqual(engine.step(), "")
        self.assertFalse(client.sent)

    def test_nonexistent_exit_is_revoked_by_observed_refusal(self):
        engine, client, player, edge, reference, far = _route_engine()
        player.answers = _route_answers(reference, far)
        client.on_send["north"] = ["You cannot go that way.", "<30hp 100m 100mv>"]
        self.assertEqual(engine.step(), "north")
        self.assertFalse(edge.active)

    def test_aggression_route_must_match_the_route_being_executed(self):
        engine, client, player, edge, reference, far = _route_engine()
        player.answers = _route_answers(reference, far)
        player.answers[4] = "((:seq *OtherExit))"
        self.assertEqual(engine.step(), "")
        self.assertFalse(client.sent)

    def test_revoked_command_and_fighting_prevent_route_dispatch(self):
        for fighting in (False, True):
            engine, client, player, edge, reference, far = _route_engine()
            player.answers = _route_answers(reference, far)
            if fighting:
                engine.memory.session.combat.fighting = True
            else:
                engine.memory.observe_commands(["look", "score"])
            self.assertEqual(engine.step(), "")
            self.assertFalse(client.sent)

    def test_changed_inputs_during_danger_query_prevent_dispatch(self):
        engine, client, player, edge, reference, far = _route_engine()
        player.answers = _route_answers(reference, far)
        player.callback = lambda: setattr(edge, "active", False) if len(player.queries) == 6 else None
        self.assertEqual(engine.step(), "")
        self.assertFalse(client.sent)

    def test_historical_target_at_current_location_licenses_look_only_once(self):
        engine, client, player, edge, reference, far = _route_engine()
        session = engine.memory.session
        session.intent.destination_id = ""
        session.room.occupant_ids.clear()
        session.evidence.append("experience", origin="gameplay", payload={"encounter_id": "old-rat", "amount": 10, "level": 1})
        current = frame(player.name, "room", session.room.room_id)
        target = frame(player.name, "encounter", "old-rat")
        responses = ["(ready)", f"({target})", f"({current})", "((:seq))", "((:seq))"]
        player.answers = list(responses)
        client.on_send["look"] = ["The Temple of Mota", "A quiet temple.", "Obvious exits:", "North", "<30hp 100m 100mv>"]
        self.assertEqual(engine.step(), "look")
        self.assertFalse(engine.memory.current_beings())
        self.assertIn(target, session.intent.investigated)
        player.answers = responses + ["nil", "(steady)", "(0)", "(10)", "nil"]
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, ["look"])

    def test_confirmed_owned_gear_licenses_one_equip_but_no_predicted_ownership(self):
        engine, client, player, responses = _gear_engine()
        player.answers = responses * 2
        client.on_send["wear sword"] = ["You wield a sword.", "<30hp 100m 100mv>"]
        self.assertEqual(engine.step(), "wear sword")
        self.assertGreater(engine.memory.session.intent.gear_invalidated_at, 0)
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, ["wear sword"])
        state = next(record.payload for record in engine.memory.session.evidence.records if record.kind == "gear_state")
        self.assertEqual(state["equipped"], [])

    def test_buy_refusal_invalidates_purse_and_source_before_replanning(self):
        engine, client, player, responses = _gear_engine("buy")
        player.answers = responses * 2
        client.on_send["buy sword"] = ["You can't afford it.", "<30hp 100m 100mv>"]
        self.assertEqual(engine.step(), "buy sword")
        self.assertEqual(engine._accepted("buy sword"), "")
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, ["buy sword"])
        state = next(record.payload for record in engine.memory.session.evidence.records if record.kind == "gear_state")
        self.assertEqual(state["owned"], [])
        self.assertEqual(state["coins"], 10)

    def test_missing_confirmed_state_prevents_projected_equip(self):
        engine, client, player, responses = _gear_engine()
        engine.memory.session.intent.gear_invalidated_at = len(engine.memory.session.evidence.records)
        player.answers = responses
        self.assertEqual(engine.step(), "")
        self.assertFalse(client.sent)

    def test_gear_verb_availability_and_coin_reserve_override_projection(self):
        for barrier in ("availability", "reserve", "price", "absent-holder"):
            with self.subTest(barrier=barrier):
                engine, client, player, responses = _gear_engine("buy")
                if barrier == "availability":
                    engine.memory.observe_commands(["look", "score"])
                elif barrier == "reserve":
                    engine.recover_gear(["sword-1"], reserve=6)
                elif barrier == "price":
                    responses[2] = responses[2].replace("(:seq) 5)", "(:seq) 1)")
                else:
                    engine.memory.session.room.occupant_ids.clear()
                player.answers = responses
                self.assertEqual(engine.step(), "")
                self.assertFalse(client.sent)

    def test_fresh_look_invalidates_unreconciled_gear_snapshot(self):
        engine, client, player, responses = _gear_engine()
        engine.observations.receive(_LOOK, "look", origin="gameplay")
        player.answers = responses
        self.assertEqual(engine.step(), "")
        self.assertFalse(client.sent)

    def test_intents_feedback_and_gear_barrier_survive_engine_recreation(self):
        engine, client, player, responses = _gear_engine()
        engine.memory.session.intent.block(engine.memory.session.room.room_id, "buy sword")
        engine.memory.session.intent.gear_invalidated_at = 3
        restored = PlaySession.from_json(engine.memory.session.to_review())
        self.assertEqual(restored.intent, engine.memory.session.intent)
        recreated = GameplayEngine(engine.channel, engine.memory, engine.knowledge, None, goal=LevelGoal(5, "cautious", 0), player=player)
        self.assertIs(recreated.memory.session.intent, engine.memory.session.intent)

    def test_aggression_nil_empty_and_known_danger_round_trip(self):
        for last, expected in (("nil", "incomplete"), ("((:seq))", "empty"), ("((:seq *Wolf))", "value")):
            status, value = decode.aggression(_answers("((:seq))", "((:seq))", "((:seq *Exit))", last))
            self.assertEqual(status, expected)
            result = KnowledgeResult("aggression", status, value, None, 0, 0, "test")
            self.assertEqual(KnowledgeResult.from_json(asdict(result)), result)


class TestGameplayOutcomes(unittest.TestCase):
    def _observed(self):
        engine = _engine(_QueueClient(), None)
        engine.observations.receive(_LOOK, "look", origin="gameplay")
        engine.observations.receive(_SCORE, "score", origin="gameplay")
        return engine, engine.memory.current_beings()[0]

    def test_observed_death_and_single_gain_map_encounter_yield(self):
        engine, target = self._observed()
        session = engine.memory.session
        session.pending_action = PendingAction("kill a goblin", target_id=target.being_id, room_id=session.room.room_id)
        engine.observations.receive(["a goblin is DEAD!!", "You receive 25 experience points."], "kill a goblin", origin="gameplay")
        record = next(record for record in session.evidence.records if record.kind == "experience")
        self.assertTrue(record.transferable)
        self.assertEqual(record.payload["encounter_id"], target.being_id)
        mapped = KmEvidenceAdapter("Player-test-Example").plan(record, session.evidence)
        self.assertEqual(mapped.status, "mapped")
        self.assertIn("som-mobile-experience (25)", mapped.expressions[0])
        self.assertFalse(engine.memory.current_beings())
        self.assertFalse(session.combat.fighting)
        engine._note_sent("kill a goblin", ["a goblin is DEAD!!"])
        self.assertFalse(session.combat.fighting)

    def test_unattributed_or_ambiguous_gain_is_retained_without_yield(self):
        for ambiguity in ("no-death", "multiple-gains", "no-target", "partial-presence", "player", "threat", "unknown-level", "duplicate-name"):
            with self.subTest(ambiguity=ambiguity):
                engine, target = self._observed()
                session = engine.memory.session
                session.combat.engage(target.being_id)
                lines = ["a goblin is DEAD!!", "You receive 25 experience points."]
                if ambiguity == "no-death":
                    lines = lines[1:]
                elif ambiguity == "multiple-gains":
                    lines.append("You receive 5 experience points.")
                elif ambiguity == "no-target":
                    session.combat.engaged.clear()
                elif ambiguity == "partial-presence":
                    session.room.presence_complete = False
                elif ambiguity == "player":
                    player = engine.memory.remember_player("Someone", room_id=session.room.room_id)
                    session.room.occupant_ids.append(player.being_id)
                elif ambiguity == "unknown-level":
                    session.progress.level = 0
                elif ambiguity == "duplicate-name":
                    other = engine.memory.remember_mobile(target.name, being_id="other-goblin", room_id=session.room.room_id)
                    session.room.occupant_ids.append(other.being_id)
                else:
                    session.combat.unidentified_threat = True
                engine.observations.receive(lines, "", origin="gameplay")
                records = [record for record in session.evidence.records if record.kind == "experience"]
                self.assertTrue(records)
                self.assertTrue(all(not record.transferable and record.payload["encounter_id"] is None for record in records))

    def test_partial_exchange_does_not_confirm_yield_or_death(self):
        engine, target = self._observed()
        engine.memory.session.combat.engage(target.being_id)
        engine.observations.receive(["a goblin is DEAD!!", "You receive 25 experience points."], "kill a goblin", origin="gameplay", complete=False)
        self.assertFalse(any(record.kind == "experience" for record in engine.memory.session.evidence.records))
        self.assertIn(target, engine.memory.current_beings())

    def test_gain_after_a_separately_observed_death_stays_unattributed(self):
        engine, target = self._observed()
        engine.memory.session.combat.engage(target.being_id)
        engine.observations.receive(["a goblin is DEAD!!"], "", origin="gameplay")
        engine.observations.receive(["You receive 25 experience points."], "", origin="gameplay")
        record = next(record for record in engine.memory.session.evidence.records if record.kind == "experience")
        self.assertIsNone(record.payload["encounter_id"])
        self.assertFalse(record.transferable)

    def test_absent_attack_target_is_removed_before_another_decision(self):
        engine, target = self._observed()
        session = engine.memory.session
        session.pending_action = PendingAction("kill a goblin", target_id=target.being_id)
        engine.observations.receive(["They're not here."], "kill a goblin", origin="gameplay")
        engine._note_sent("kill a goblin", ["They're not here."])
        self.assertFalse(engine.memory.current_beings())
        self.assertFalse(session.combat.fighting)
        self.assertEqual(engine._accepted("kill a goblin"), "")

    def test_equipment_loss_invalidates_old_gear_without_inventing_new_state(self):
        engine, client, player, responses = _gear_engine()
        engine.observations.receive(["A guard disarms you!"], "", origin="gameplay")
        player.answers = responses
        self.assertEqual(engine.step(), "")
        self.assertFalse(client.sent)


if __name__ == "__main__":
    unittest.main()
