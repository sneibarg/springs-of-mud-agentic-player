import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.GameplayIntent import GameplayIntent
from som_agentic_player.channel.PlayError import PlayError
from tests.test_knowledge_gameplay import _gear_engine, _route_answers
from som_agentic_player.km.KmSyntax import frame


_COMPLETE = ["(complete)", "((:seq))", "((:seq))", "nil", "(0)", "(*Confirmed)"]
_LEVEL_SAVE = ["nil", "(steady)", "(0)", "(10)", '((:seq (:args survey "information / communication" save "")))']


def _completed_engine():
    engine, client, player, _responses = _gear_engine()
    engine.memory.observe_commands(["look", "score", "wear", "buy", "get", "save", "north"])
    state = next(record.payload for record in engine.memory.session.evidence.records if record.kind == "gear_state")
    state.update(state_id="equipped-observed", equipped=["sword-1"])
    engine.memory.session.evidence.append("gear_state", origin="gameplay", payload=state, transferable=True)
    client.on_send["save"] = ["Saved.", "<30hp 100m 100mv>"]
    return engine, client, player, state


class TestGearCompletion(unittest.TestCase):
    def test_confirmed_completion_resumes_level_with_a_new_request_in_the_same_step(self):
        engine, client, player, _state = _completed_engine()
        player.answers = _COMPLETE + _LEVEL_SAVE * 2
        self.assertEqual(engine.step(), "save")
        self.assertEqual(engine.memory.session.intent.wanted_item_ids, [])
        self.assertEqual(engine.memory.session.inference.active_request.kind, "level")
        self.assertEqual(engine.memory.session.progress.saves, 1)
        regear_queries = sum("som-regear-status" in query for query in player.queries)
        self.assertEqual(regear_queries, 1)
        self.assertEqual(engine.step(), "save")
        self.assertEqual(client.sent, ["save", "save"])
        self.assertEqual(sum("som-regear-status" in query for query in player.queries), regear_queries)

    def test_missing_unconfirmed_or_stale_local_evidence_does_not_complete(self):
        for barrier in ("invalidated", "unconfirmed", "model-only", "wrong-room", "wrong-level", "not-owned", "not-equipped", "missing-equipped", "malformed-owned"):
            with self.subTest(barrier=barrier):
                engine, client, player, state = _completed_engine()
                if barrier == "invalidated":
                    engine.memory.session.intent.gear_invalidated_at = len(engine.memory.session.evidence.records)
                else:
                    if barrier == "unconfirmed":
                        state["confirmed"] = False
                    elif barrier == "wrong-room":
                        state["room_id"] = "another-room"
                    elif barrier == "wrong-level":
                        state["level"] = 2
                    elif barrier == "not-owned":
                        state["owned"] = []
                    elif barrier == "not-equipped":
                        state["equipped"] = []
                    elif barrier == "missing-equipped":
                        state.pop("equipped")
                    elif barrier == "malformed-owned":
                        state["owned"] = [None]
                    if barrier == "model-only":
                        # Only the pre-completion, unequipped server state may be used.
                        engine.memory.session.intent.gear_invalidated_at = len(engine.memory.session.evidence.records)
                    engine.memory.session.evidence.append("gear_state", origin="gameplay", source="model" if barrier == "model-only" else "server", payload=state, transferable=barrier != "model-only")
                player.answers = list(_COMPLETE)
                self.assertEqual(engine.step(), "")
                self.assertEqual(engine.memory.session.intent.wanted_item_ids, ["sword-1"])
                self.assertEqual(client.sent, [])

    def test_a_stale_km_completion_cannot_release_the_objective(self):
        engine, client, player, _state = _completed_engine()
        player.answers = list(_COMPLETE)
        player.callback = lambda: setattr(engine.memory.session.room, "revision", engine.memory.session.room.revision + 1)
        self.assertEqual(engine.step(), "")
        self.assertEqual(engine.memory.session.intent.wanted_item_ids, ["sword-1"])
        self.assertEqual(client.sent, [])

    def test_newer_contradictory_server_state_overrides_a_previous_completed_state(self):
        engine, client, player, state = _completed_engine()
        state["equipped"] = []
        engine.memory.session.evidence.append("gear_state", origin="gameplay", payload=state, transferable=True)
        player.answers = list(_COMPLETE)
        self.assertEqual(engine.step(), "")
        self.assertEqual(engine.memory.session.intent.wanted_item_ids, ["sword-1"])
        self.assertFalse(client.sent)

    def test_every_requested_piece_must_be_owned_and_equipped(self):
        engine, client, player, state = _completed_engine()
        engine.recover_gear(["sword-1", "shield-1"])
        player.answers = list(_COMPLETE)
        self.assertEqual(engine.step(), "")
        self.assertEqual(engine.memory.session.intent.wanted_item_ids, ["sword-1", "shield-1"])
        state["owned"].append({"item_id": "shield-1", "keyword": "shield", "usable": True, "worn_slot": "shield"})
        state["equipped"].append("shield-1")
        engine.memory.session.evidence.append("gear_state", origin="gameplay", payload=state, transferable=True)
        player.answers = _COMPLETE + _LEVEL_SAVE
        self.assertEqual(engine.step(), "save")
        self.assertEqual(engine.memory.session.intent.wanted_item_ids, [])

    def test_completion_without_a_level_goal_is_checkpointed_and_waits(self):
        engine, client, player, _state = _completed_engine()
        engine.goal = None
        checkpoints = []
        engine.memory.checkpoint_callback = lambda: checkpoints.append(list(engine.memory.session.intent.wanted_item_ids))
        player.answers = list(_COMPLETE)
        self.assertEqual(engine.step(), "")
        self.assertEqual(engine.memory.session.intent.wanted_item_ids, [])
        self.assertEqual(checkpoints, [[]])
        self.assertFalse(client.sent)

    def test_completion_preserves_and_resumes_an_existing_route_objective(self):
        engine, client, player, _state = _completed_engine()
        memory = engine.memory
        destination = memory.room_named("Cellar")
        engine.travel_to(destination.room_id)
        edge = memory.room_by_id(memory.session.room.room_id).exit_records[0]
        room_record = next(record for record in reversed(memory.session.evidence.records) if record.kind == "room")
        reference = frame(player.name, "exit", room_record.observation_id + ":" + edge.exit_id)
        far = frame(player.name, "room", destination.room_id)
        player.answers = _COMPLETE + _route_answers(reference, far)
        client.on_send["north"] = ["The gate is locked.", "<30hp 100m 100mv>"]
        self.assertEqual(engine.step(), "north")
        self.assertEqual(memory.session.intent.wanted_item_ids, [])
        self.assertEqual(memory.session.intent.destination_id, destination.room_id)
        self.assertEqual(client.sent, ["north"])

    def test_checkpoint_failure_after_completion_prevents_followup_action(self):
        engine, client, player, _state = _completed_engine()
        player.answers = _COMPLETE + _LEVEL_SAVE
        def unavailable():
            raise PlayError("Checkpoint unavailable")
        engine.memory.checkpoint_callback = unavailable
        with self.assertRaises(PlayError):
            engine.step()
        self.assertFalse(client.sent)

    def test_unfinished_gear_objective_still_waits_during_combat_or_unknown_location(self):
        for barrier in ("combat", "room"):
            engine, client, player, _state = _completed_engine()
            if barrier == "combat":
                engine.memory.session.combat.fighting = True
            else:
                engine.memory.session.room.current = False
                engine.memory.session.look_unread = True
            self.assertEqual(engine.step(), "")
            self.assertEqual(engine.memory.session.intent.wanted_item_ids, ["sword-1"])
            self.assertFalse(player.queries)
            self.assertFalse(client.sent)

    def test_intent_completion_leaves_other_session_policies_intact(self):
        intent = GameplayIntent(destination_id="Cellar", wanted_item_ids=["sword"], investigated=["rat"], blocked_actions=["room:buy sword"], gear_invalidated_at=7, reserve=3)
        self.assertFalse(intent.complete_gear_recovery(["sword"], []))
        self.assertEqual(intent.wanted_item_ids, ["sword"])
        self.assertTrue(intent.complete_gear_recovery(["sword"], ["sword"]))
        self.assertEqual(intent.destination_id, "Cellar")
        self.assertEqual(intent.blocked_actions, ["room:buy sword"])
        self.assertEqual(intent.gear_invalidated_at, 7)
        self.assertEqual(intent.reserve, 3)


if __name__ == "__main__":
    unittest.main()
