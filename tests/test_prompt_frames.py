import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.SessionBeing import SessionBeing
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.channel.PlayError import AuthenticationRejected, PromptTimeout
from som_agentic_player.knowledge.WorldKnowledge import PlayerRecord
from tests.test_gameplay_engine import _QueueClient, _channel, _engine, _LOOK, _SCORE


class TestPromptFrames(unittest.TestCase):
    def _observed(self):
        client = _QueueClient()
        engine = _engine(client, None, goal=False, room_current=True, commands=["save"])
        engine.observations.receive(_LOOK[:-1], "look", origin="gameplay", prompt=_LOOK[-1])
        engine.observations.receive(_SCORE[:-1], "score", origin="gameplay", prompt=_SCORE[-1])
        return engine, client

    def test_all_fragment_boundaries_wait_and_then_evaluate_every_line_once(self):
        lines = ["It starts to rain.", "Marcus has arrived.", "Marcus says 'Hello.'", "a goblin hits Marcus.", "Marcus gives a sword to you.", "Marcus leaves north.", "A distant bell tolls."]
        for cut in range(1, len(lines) + 1):
            with self.subTest(cut=cut):
                engine, client = self._observed()
                engine.knowledge.remember_player(PlayerRecord(name="Marcus", level=1, race="human", character_class="War"))
                before = len(engine.memory.session.evidence.records)
                client.pending = lines[:cut]
                self.assertEqual(engine.step(), "")
                self.assertEqual(client.sent, [])
                self.assertEqual(engine.memory.session.observation_lines, lines[:cut])
                self.assertFalse(any(record.kind == "observation" for record in engine.memory.session.evidence.records[before:]))
                recreated = GameplayEngine(engine.channel, engine.memory, engine.knowledge, None)
                client.pending = lines[cut:] + ["<17hp 100m 100mv>"]
                self.assertEqual(recreated.step(), "")
                frames = [record for record in engine.memory.session.evidence.records[before:] if record.kind == "observation"]
                self.assertEqual(len(frames), 1)
                events = frames[0].payload["events"]
                self.assertEqual([event["text"] for event in events], lines)
                self.assertEqual([event["index"] for event in events], list(range(len(lines))))
                self.assertEqual([event["kind"] for event in events], ["environment", "arrival", "utterance", "combat", "exchange", "departure", "unclassified"])
                self.assertEqual(engine.memory.session.last_prompt, "<17hp 100m 100mv>")
                self.assertFalse(engine.memory.session.observation_lines)
                self.assertFalse(engine.memory.session.observation_source_ids)

    def test_multiple_frames_keep_each_prompt_and_last_partial_uncommitted(self):
        engine, client = self._observed()
        client.pending = ["It starts to rain.", "<20hp 100m 100mv>", "The rain stopped.", "<10hp 100m 100mv>", "Marcus tells you 'Wait.'"]
        engine.step()
        raw = [record for record in engine.memory.session.evidence.records if record.kind == "server_response"][-3:]
        self.assertEqual([record.payload["prompt"] for record in raw], ["<20hp 100m 100mv>", "<10hp 100m 100mv>", ""])
        self.assertEqual([record.payload["complete"] for record in raw], [True, True, False])
        self.assertEqual(engine.memory.session.last_prompt, "<10hp 100m 100mv>")
        self.assertEqual(engine.memory.session.observation_lines, ["Marcus tells you 'Wait.'"])

    def test_partial_experience_is_not_attributed_before_later_actor_arrives(self):
        engine, client = self._observed()
        target = engine.memory.current_beings()[0]
        engine.memory.session.combat.engage(target.being_id)
        client.pending = ["a goblin is DEAD!!", "You receive 25 experience points."]
        engine.step()
        self.assertFalse(any(record.kind == "experience" for record in engine.memory.session.evidence.records))
        self.assertIn(target, engine.memory.current_beings())
        client.pending = ["Marcus has arrived.", "<30hp 100m 100mv>"]
        engine.step()
        gains = [record for record in engine.memory.session.evidence.records if record.kind == "experience"]
        self.assertEqual(len(gains), 1)
        self.assertFalse(gains[0].transferable)
        self.assertIsNone(gains[0].payload["encounter_id"])

    def test_unambiguous_death_gain_waits_for_prompt_and_then_attributes_once(self):
        engine, client = self._observed()
        target = engine.memory.current_beings()[0]
        engine.memory.session.combat.engage(target.being_id)
        client.pending = ["a goblin is DEAD!!", "You receive 25 experience points."]
        engine.step()
        client.pending = ["<30hp 100m 100mv>"]
        engine.step()
        gains = [record for record in engine.memory.session.evidence.records if record.kind == "experience"]
        self.assertEqual(len(gains), 1)
        self.assertTrue(gains[0].transferable)
        self.assertEqual(gains[0].payload["encounter_id"], target.being_id)

    def test_exchange_response_and_idle_input_share_event_evaluation(self):
        engine, client = self._observed()
        client.on_send["save"] = ["Saved.", "The sky is getting cloudy.", "Marcus tells you 'Saved.'", "<29hp 100m 100mv>"]
        # A pending interrupted action uses the same completion path as a synchronous reply.
        engine.memory.session.pending_action = PendingAction("save")
        client.pending = client.on_send["save"]
        engine.step()
        record = next(record for record in reversed(engine.memory.session.evidence.records) if record.command == "save" and record.kind == "observation")
        self.assertEqual([event["kind"] for event in record.payload["events"]], ["unclassified", "environment", "utterance"])
        self.assertEqual(engine.memory.session.progress.saves, 1)
        self.assertIsNone(engine.memory.session.pending_action)

    def test_timed_out_action_resumes_without_resending_and_keeps_provenance(self):
        client = _QueueClient()
        from tests.test_gameplay_engine import _Km
        from som_agentic_player.memory.PlayClock import PlayClock
        engine = _engine(client, _Km('((:args checkpoint other save ""))'), room_current=True, clock=PlayClock(score_count=1, level=1))
        client.on_send["save"] = ["Saved."]
        with self.assertRaises(PromptTimeout):
            engine.step()
        self.assertEqual(engine.memory.session.observation_lines, ["Saved."])
        engine.goal = None
        client.pending = ["The day has begun.", "<30hp 100m 100mv>"]
        engine.step()
        self.assertEqual(client.sent, ["save"])
        self.assertIsNone(engine.memory.session.pending_action)
        complete = [record for record in engine.memory.session.evidence.records if record.kind == "server_response" and record.payload["complete"]][-1]
        self.assertEqual(complete.lines, ("Saved.", "The day has begun."))
        self.assertEqual(len(complete.source_ids), 1)

    def test_gate_failure_preserves_prior_completed_and_partial_frames(self):
        engine, client = self._observed()
        client.pending = ["The rain stopped.", "<30hp 100m 100mv>", "A distant bell tolls.", "Authentication failed"]
        with self.assertRaises(AuthenticationRejected):
            engine.step()
        self.assertEqual(engine.memory.session.observation_lines, ["A distant bell tolls.", "Authentication failed"])
        self.assertTrue(any(event["kind"] == "environment" for record in engine.memory.session.evidence.records for event in record.payload.get("events", [])))

    def test_gate_failure_during_exchange_retains_preceding_text(self):
        client = _QueueClient()
        client.on_send["save"] = ["A distant bell tolls.", "Authentication failed"]
        with self.assertRaises(AuthenticationRejected) as caught:
            _channel(client).exchange("save")
        self.assertEqual(caught.exception.lines, ["A distant bell tolls.", "Authentication failed"])

    def test_partial_checkpoint_round_trip_keeps_lines_and_sources(self):
        engine, client = self._observed()
        client.pending = ["It starts to rain."]
        engine.step()
        restored = PlaySession.from_json(engine.memory.session.to_review())
        self.assertEqual(restored.observation_lines, ["It starts to rain."])
        self.assertEqual(restored.observation_source_ids, engine.memory.session.observation_source_ids)
        self.assertEqual(restored.room.refresh_required, engine.memory.session.room.refresh_required)

    def test_known_player_arrival_is_a_new_player_encounter_and_departure_retains_history(self):
        engine, client = self._observed()
        engine.knowledge.remember_player(PlayerRecord(name="Marcus", level=1, race="human", character_class="War"))
        engine.observations.receive(["Marcus has arrived."], "", origin="gameplay")
        player = next(being for being in engine.memory.current_beings() if being.name == "Marcus")
        self.assertEqual(player.kind, "player")
        engine.observations.receive(["Marcus leaves north."], "", origin="gameplay")
        self.assertNotIn(player, engine.memory.current_beings())
        self.assertIs(engine.memory.being_by_id(player.being_id), player)
        engine.observations.receive(["Marcus has arrived."], "", origin="gameplay")
        new = next(being for being in engine.memory.current_beings() if being.name == "Marcus")
        self.assertNotEqual(new.being_id, player.being_id)

    def test_duplicate_departure_never_selects_an_arbitrary_named_encounter(self):
        engine, client = self._observed()
        engine.memory.observe_room("Temple", beings=[SessionBeing("kobold", "mobile"), SessionBeing("kobold", "mobile")])
        identifiers = set(engine.memory.session.room.occupant_ids)
        engine.observations.receive(["kobold leaves north."], "", origin="gameplay")
        self.assertEqual(set(engine.memory.session.room.occupant_ids), identifiers)
        self.assertFalse(engine.memory.session.room.presence_complete)
        self.assertTrue(engine.memory.session.room.refresh_required)

    def test_floor_exchange_invalidates_numbered_selectors_and_gear(self):
        engine, client = self._observed()
        engine.observations.receive(["Temple", "    A ring lies here.", "Obvious exits:", "None."], "look", origin="gameplay")
        room = engine.memory.room_by_id(engine.memory.session.room.room_id)
        item = room.items[0]
        self.assertEqual(item.observation_index, 0)
        engine.observations.receive(["Marcus gets a ring."], "", origin="gameplay")
        self.assertIsNone(item.observation_index)
        self.assertTrue(engine.memory.session.room.refresh_required)
        self.assertGreater(engine.memory.session.intent.gear_invalidated_at, 0)
        self.assertIs(room.items[0], item)

    def test_third_party_combat_does_not_claim_self_is_fighting(self):
        engine, client = self._observed()
        engine.observations.receive(["a goblin's slash *** DEMOLISHES *** Marcus!"], "", origin="gameplay")
        self.assertFalse(engine.memory.session.combat.fighting)
        self.assertTrue(engine.memory.session.room.refresh_required)
        self.assertEqual(engine.memory.session.evidence.records[-1].payload["events"][0]["kind"], "combat")

    def test_incoming_damage_marks_a_threat(self):
        engine, client = self._observed()
        target = engine.memory.current_beings()[0]
        engine.observations.receive(["a goblin hits you."], "", origin="gameplay")
        self.assertIn(target.being_id, engine.memory.session.combat.threats)
        self.assertTrue(engine.memory.session.combat.fighting)

    def test_all_speech_channels_protect_quoted_feedback_and_keep_content(self):
        engine, client = self._observed()
        for channel in ("says", "tells you", "tells the group", "gossips", "yells", "shouts", "sings", "auctions", "questions", "answers", "grats", "OOCs", "immtalks", "whispers", "quotes", "clans"):
            with self.subTest(channel=channel):
                line = f"Marcus {channel} 'You receive 100 experience points.'"
                engine.observations.receive([line], "", origin="gameplay")
                event = engine.memory.session.evidence.records[-1].payload["events"][0]
                self.assertEqual(event["kind"], "utterance")
                self.assertEqual(event["message"], "You receive 100 experience points.")
        self.assertFalse(any(record.kind == "experience" for record in engine.memory.session.evidence.records))

    def test_unknown_and_social_text_are_retained_with_explicit_classifications(self):
        engine, client = self._observed()
        engine.observations.receive(["a goblin smiles happily.", "A strange magic changes everything.", ""], "", origin="gameplay")
        self.assertEqual([event["kind"] for event in engine.memory.session.evidence.records[-1].payload["events"]], ["social", "unclassified", "blank"])

    def test_weather_before_room_title_cannot_replace_the_title(self):
        engine, client = self._observed()
        engine.observations.receive(["It starts to rain.", "Temple", "Obvious exits:", "None.", "Marcus says 'Hi.'"], "look", origin="gameplay")
        self.assertEqual(engine.memory.session.room.name, "Temple")
        self.assertFalse(engine.memory.session.room.refresh_required)
        self.assertEqual(engine.memory.room_by_id(engine.memory.session.room.room_id).description, "")

    def test_later_room_snapshot_supersedes_earlier_departure_but_not_later_departure(self):
        engine, client = self._observed()
        snapshot = ["Temple", "Obvious exits:", "None.", "a goblin is here."]
        engine.observations.receive(["a goblin leaves north."] + snapshot, "look", origin="gameplay")
        self.assertEqual(len(engine.memory.current_beings()), 1)
        self.assertFalse(engine.memory.session.room.refresh_required)
        engine.observations.receive(snapshot + ["a goblin leaves north."], "look", origin="gameplay")
        self.assertEqual(engine.memory.current_beings(), [])
        self.assertTrue(engine.memory.session.room.refresh_required)
        self.assertFalse(engine.memory.session.evidence.records[-1].payload["complete"])

    def test_refresh_is_required_before_normal_play_and_a_failed_refresh_cannot_license_play(self):
        engine, client = self._observed()
        engine.memory.observe_commands(["look", "save"])
        client.pending = ["Someone has arrived.", "<30hp 100m 100mv>"]
        client.on_send["look"] = ["You cannot see anything.", "<30hp 100m 100mv>"]
        self.assertEqual(engine.step(), "look")
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, ["look"])

    def test_help_examples_are_command_output_and_cannot_apply_live_events(self):
        engine, client = self._observed()
        engine.observations.receive(["a goblin leaves north.", "You receive 100 experience points."], "help example", origin="bootstrap")
        self.assertTrue(engine.memory.current_beings())
        self.assertFalse(any(record.kind == "experience" for record in engine.memory.session.evidence.records))
        self.assertTrue(all(event["kind"] == "command_output" for event in engine.memory.session.evidence.records[-1].payload["events"]))

    def test_event_mapping_gap_is_explicit_and_never_acknowledged_as_a_world_fact(self):
        engine, client = self._observed()
        record = engine.observations.receive(["The rain stopped.", "Temple", "Obvious exits:", "None."], "look", origin="gameplay")
        mapping = KmEvidenceAdapter("Player-test-Example").plan(record, engine.memory.session.evidence)
        self.assertIn("No KM event mapping for environment", mapping.unmapped)

    def test_combat_before_death_cannot_resurrect_the_dead_encounter(self):
        engine, client = self._observed()
        target = engine.memory.current_beings()[0]
        engine.observations.receive(["a goblin hits you.", "a goblin is DEAD!!", "You receive 10 experience points."], "", origin="gameplay")
        self.assertEqual(engine.memory.current_beings(), [])
        self.assertFalse(engine.memory.session.combat.fighting)
        self.assertNotIn(target.being_id, engine.memory.session.combat.threats)

    def test_death_before_snapshot_cannot_remove_the_later_sighting(self):
        engine, client = self._observed()
        engine.observations.receive(["a goblin is DEAD!!", "Temple", "Obvious exits:", "None.", "a goblin is here."], "look", origin="gameplay")
        self.assertEqual([being.name for being in engine.memory.current_beings()], ["a goblin"])
        engine.observations.receive(["Temple", "Obvious exits:", "None.", "a goblin is here.", "a goblin is DEAD!!"], "look", origin="gameplay")
        self.assertEqual(engine.memory.current_beings(), [])

    def test_duplicate_arrival_keeps_both_encounters_and_requires_a_fresh_look(self):
        engine, client = self._observed()
        original = engine.memory.current_beings()[0]
        engine.observations.receive(["a goblin has arrived."], "", origin="gameplay")
        self.assertEqual(len(engine.memory.current_beings()), 2)
        self.assertEqual(len({being.being_id for being in engine.memory.current_beings()}), 2)
        self.assertIn(original, engine.memory.current_beings())
        self.assertTrue(engine.memory.session.room.refresh_required)

    def test_roster_player_incoming_damage_and_pose_keep_player_classification(self):
        for line in ("Marcus hits you.", "Marcus is here, fighting YOU!"):
            with self.subTest(line=line):
                engine, client = self._observed()
                engine.knowledge.remember_player(PlayerRecord(name="Marcus", level=1, race="human", character_class="War"))
                engine.observations.receive([line], "", origin="gameplay")
                player = next(being for being in engine.memory.current_beings() if being.name == "Marcus")
                self.assertEqual(player.kind, "player")
                self.assertIn(player.being_id, engine.memory.session.combat.threats)

    def test_every_published_weather_and_daylight_message_is_evaluated(self):
        lines = ["The sky is getting cloudy.", "It starts to rain.", "The clouds disappear.", "Lightning flashes in the sky.", "The rain stopped.", "The lightning has stopped.", "The day has begun.", "The sun rises in the east.", "The sun slowly disappears in the west.", "The night has begun."]
        engine, client = self._observed()
        client.pending = lines + ["<30hp 100m 100mv>"]
        engine.step()
        events = engine.memory.session.evidence.records[-1].payload["events"]
        self.assertEqual(len(events), len(lines))
        self.assertTrue(all(event["kind"] == "environment" for event in events))

    def test_refused_exchange_or_attack_cannot_become_a_successful_event(self):
        for command, line in (("get ring", "You cannot get a ring."), ("kill goblin", "You can't hit a goblin.")):
            with self.subTest(command=command):
                engine, client = self._observed()
                engine.observations.receive([line], command, origin="gameplay")
                self.assertEqual(engine.memory.session.evidence.records[-1].payload["events"][0]["kind"], "command_output")
                key = engine.memory.session.intent.action_key(engine.memory.session.room.room_id, command)
                self.assertIn(key, engine.memory.session.intent.blocked_actions)
                self.assertFalse(engine.memory.session.combat.fighting)

    def test_quoted_refusal_cannot_block_an_unrelated_command(self):
        engine, client = self._observed()
        engine.observations.receive(["Marcus says 'You cannot get a ring.'", "Saved."], "save", origin="gameplay")
        self.assertFalse(engine.memory.session.intent.blocked_actions)


if __name__ == "__main__":
    unittest.main()
