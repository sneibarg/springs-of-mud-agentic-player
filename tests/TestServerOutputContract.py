import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.knowledge.WorldKnowledge import PlayerRecord
from som_agentic_player.net.telnet.PromptProtocol import is_prompt
from som_agentic_player.observe.GameEventObservation import GameEventObservation
from som_agentic_player.observe.HelpReader import parse_command_names
from som_agentic_player.observe.MemoryObservation import parse_score
from som_agentic_player.observe.WorldReader import parse_areas, parse_room
from som_agentic_player.text.OutputPatterns import match_output
from som_agentic_player.text.SocialMessages import SOCIAL_MESSAGES
from tests.test_gameplay_engine import _LOOK, _QueueClient, _channel, _engine


CONTRACT = json.loads((Path(__file__).parent / "fixtures/server_output_contract.json").read_text(encoding="utf8"))


class TestServerOutputContract(unittest.TestCase):
    def test_collection_payload_and_combat_threshold_samples(self):
        for sample in CONTRACT["messages"]:
            with self.subTest(source=sample["source"], text=sample["text"]):
                self.assertIsNotNone(match_output(sample["rule"], sample["text"]))

    def test_all_current_area_credits_match_the_server_two_column_layout(self):
        credits = []
        for area in CONTRACT["areas"]:
            levels = area["levels"]
            label = "{ All }" if levels == "All" else "{None }" if levels == "None" else "{" + levels.rjust(5) + "}" if levels else ""
            credits.append((label + " " + area["author"].ljust(7) + " " + area["name"]).strip())
        height = (len(credits) + 1) // 2
        rows = [f"{credits[index]:<39}{credits[index + height] if index + height < len(credits) else '':<39}" for index in range(height)]
        actual = {(record.name, record.author, record.level_range.strip()) for record in parse_areas(rows)}
        self.assertEqual(actual, {(area["name"], area["author"], area["levels"]) for area in CONTRACT["areas"]})

    def test_every_social_template_stays_out_of_combat_and_exchange_handling(self):
        lines = []
        tokens = {"n": "Marcus", "N": "Janky", "e": "he", "E": "she", "m": "him", "M": "her", "s": "his", "S": "her", "$": "$"}
        for template in SOCIAL_MESSAGES:
            text = re.sub(r"\$([nNeEmMsS$])", lambda match: tokens[match[1]], template).replace("%actor%", "Marcus").replace("%target%", "Janky")
            lines.append(text[:1].upper() + text[1:])
        engine = _engine(_QueueClient(), None, goal=False)
        events = GameEventObservation(engine.memory, engine.knowledge).evaluate(lines)
        for event in events:
            with self.subTest(text=event["text"]):
                self.assertIn(event["kind"], {"social", "utterance"})

    def test_social_collisions_do_not_mutate_live_room_or_combat(self):
        engine = _engine(_QueueClient(), None, goal=False)
        engine.observations.receive(_LOOK[:-1], "look", origin="gameplay")
        before = engine.memory.session.room.to_review()
        gear_before = engine.memory.session.intent.gear_invalidated_at
        lines = ["Marcus gives a round of applause.", "Marcus gets down on one knee and romantically proposes to you.", "Marcus drops his pants and gives you the vertical smile!", "Marcus tosses a pie at Janky and hits him right in the FACE!"]
        record = engine.observations.receive(lines, "", origin="gameplay")
        self.assertEqual([event["kind"] for event in record.payload["events"]], ["social"] * len(lines))
        self.assertEqual(engine.memory.session.room.to_review(), before)
        self.assertEqual(engine.memory.session.intent.gear_invalidated_at, gear_before)
        self.assertFalse(engine.memory.session.combat.fighting)

    def test_compact_exit_pages_replace_presence_and_keep_items_and_furniture(self):
        lines = ["Temple of Mota", "A quiet temple.", "    A sword is here.", "[Exits: north south up]", "Marcus is resting on a bench.", "(White Aura) A healer is here, selling spells."]
        room = parse_room(lines, [PlayerRecord(name="Marcus", level=1, race="human", character_class="War")])
        self.assertTrue(room.complete)
        self.assertEqual(room.room.exits, ["north", "south", "up"])
        self.assertEqual(room.room.item_lines, ["A sword is here."])
        self.assertEqual([player.name for player in room.players_present], ["Marcus"])
        self.assertEqual(room.mobiles[0].auras, ["White Aura"])
        empty = parse_room(["A sealed room", "[Exits: none]"], [])
        self.assertTrue(empty.complete)
        self.assertEqual(empty.room.exits, [])
        self.assertFalse(parse_room(["A partial room", "[Exits: north sideways]"], []).complete)

    def test_compact_exit_movement_frames_confirm_the_destination(self):
        engine = _engine(_QueueClient(), None, goal=False)
        engine.observations.receive(_LOOK[:-1], "look", origin="gameplay")
        origin = engine.memory.session.room.room_id
        engine.memory.session.room.depart("north")
        record = engine.observations.receive(["The next room", "A hallway.", "[Exits: south]"], "north", origin="gameplay")
        self.assertEqual(record.kind, "room")
        self.assertTrue(engine.memory.session.room.current)
        self.assertEqual(engine.memory.session.room.name, "The next room")
        self.assertNotEqual(engine.memory.session.room.room_id, origin)

    def test_collection_movement_guards_restore_the_origin_and_block_the_action(self):
        guards = [sample for sample in CONTRACT["messages"] if sample["rule"] == "movement_refusal"]
        for sample in guards:
            with self.subTest(text=sample["text"]):
                engine = _engine(_QueueClient(), None, goal=False)
                engine.observations.receive(_LOOK[:-1], "look", origin="gameplay")
                origin = engine.memory.session.room.room_id
                engine.memory.session.room.depart("north")
                engine.observations.receive([sample["text"]], "north", origin="gameplay")
                self.assertEqual(engine.memory.session.room.room_id, origin)
                self.assertTrue(engine.memory.session.room.current)
                self.assertEqual(engine.memory.session.room.movement_origin_id, "")
                self.assertTrue(any(record.kind == "action_feedback" and record.payload["refused"] for record in engine.memory.session.evidence.records))

    def test_signed_score_values_preserve_incapacitated_health(self):
        lines = ["You are Janky the new one, level 1, 17 years old (2 hours).", "You have -4/20 hit, -1/10 mana, -3/20 movement.", "You need -10 exp to level.", "You are incapacitated."]
        score = parse_score(lines)
        self.assertIsNotNone(score)
        self.assertEqual((score.hit, score.max_hit, score.exp_to_level, score.position), (-4, 20, -10, "incapacitated"))

    def test_server_prompt_variants_close_exactly_one_exchange(self):
        for prompt in ["<-4hp 10m 20mv>", "<20/20 10m 20mv>", "<20/2010/1020/20>", "<AFK><20hp 10m 20mv>", "<10m 20mv>", "<100>"]:
            with self.subTest(prompt=prompt):
                self.assertTrue(is_prompt(prompt))
                client = _QueueClient()
                client.on_send["score"] = ["server output", prompt]
                channel = _channel(client)
                self.assertEqual(channel.exchange("score"), ["server output"])
                self.assertEqual(channel.last_prompt, prompt)
        for text in ["<AFK>", "<worn on feet>", "<20hp", "<-4hp> trailing text", "Marcus says '<20hp>'"]:
            self.assertFalse(is_prompt(text))
        self.assertEqual(match_output("prompt_hit", "<AFK><-4hp 10m>")["hit"], "-4")
        self.assertIsNone(match_output("prompt_hit", "<20/20 10m>"))

    def test_consider_lucky_is_feedback_while_ordinary_quotes_remain_speech(self):
        engine = _engine(_QueueClient(), None, goal=False)
        engine.observations.receive(_LOOK[:-1], "look", origin="gameplay")
        target = engine.memory.current_beings()[0]
        line = target.name[:1].upper() + target.name[1:] + " says 'Do you feel lucky, punk?'."
        record = engine.observations.receive([line], "consider " + target.name, origin="gameplay")
        self.assertEqual(record.payload["reading"]["outlook"], "risky")
        self.assertEqual(record.payload["events"][0]["kind"], "command_output")
        ordinary = engine.observations.receive([line], "", origin="gameplay")
        self.assertEqual(ordinary.payload["events"][0]["kind"], "utterance")

    def test_spell_notices_are_not_arrivals_or_departures(self):
        engine = _engine(_QueueClient(), None, goal=False)
        engine.observations.receive(_LOOK[:-1], "look", origin="gameplay")
        before = engine.memory.session.room.to_review()
        record = engine.observations.receive(["Marcus appears to be blinded.", "The shield protecting Marcus vanishes.", "The white aura around Marcus's body vanishes.", "Your sores vanish."], "", origin="gameplay")
        self.assertTrue(all(event["kind"] == "command_output" for event in record.payload["events"]))
        self.assertEqual(engine.memory.session.room.to_review(), before)

    def test_immortal_channel_requires_an_observed_player_name(self):
        engine = _engine(_QueueClient(), None, goal=False)
        engine.knowledge.remember_player(PlayerRecord(name="Marcus", level=60, race="human", character_class="IMP"))
        events = GameEventObservation(engine.memory, engine.knowledge).evaluate(["Marcus: You cannot go north.", "Armor: pierce: 0 bash: 0"])
        self.assertEqual(events[0]["kind"], "utterance")
        self.assertEqual(events[0]["channel"], "immtalk")
        self.assertNotEqual(events[1]["kind"], "utterance")

    def test_collection_symbol_commands_remain_available(self):
        self.assertEqual(parse_command_names(["".join(f"{name:<12}" for name in [",", ".", ";", "look", "say", "who"])]), [",", ".", ";", "look", "say", "who"])
        self.assertEqual(parse_command_names(["!", "PASSWORD", "this is prose"]), [])

    def test_special_speech_and_incantation_producers(self):
        for text in ["Marcus mumbles 'bloody kids will be the death of us all.'", "Marcus screams 'PROTECT THE INNOCENT!!  BANZAI!!'"]:
            with self.subTest(text=text):
                self.assertIsNotNone(match_output("speech", text))
        for text in ["Marcus utters the words, 'fireball'.", "Marcus utters the word 'abrazak'.", "Marcus utters a word of divine power!"]:
            with self.subTest(text=text):
                self.assertIsNotNone(match_output("background", text))

    def test_ratio_prompts_do_not_invent_health_when_fields_are_unlabeled(self):
        engine = _engine(_QueueClient(), None, goal=False)
        engine.memory.session.combat.hit = 17
        engine.memory.session.last_prompt = "<10/20 30/40>"
        self.assertEqual(engine._prompt_hit(), 17)
        engine.memory.session.last_prompt = "<-4hp 10m 20mv>"
        self.assertEqual(engine._prompt_hit(), -4)
