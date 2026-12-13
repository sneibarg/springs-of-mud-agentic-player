import json
import unittest
from unittest.mock import patch

from som_agentic_player.bootstrap.Bootstrapper import Bootstrapper
from som_agentic_player.channel.CommandChannel import CommandChannel
from som_agentic_player.channel.PlayError import PromptTimeout
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.memory.ConsiderOpponent import parse_consider
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.play.GameplayEngine import GameplayEngine
from tests.test_bootstrapper import _Clock, _ScriptedClient
from tests.test_evidence_handoff import _Player


def npc_bootstrap(*, defer=True, consider=True, heal=False, room_lines=None, player_name="Player-account-Example"):
    replies = {"commands": ["look        consider    " if consider else "look        "], "help look": ["LOOK", "Look around."], "help consider": ["CONSIDER", "Consider someone."], "areas": ["[1-5] Romy: Temple"], "who": ["[1 human Mag] Example the agent", "[1 human Mag] Friend the visitor", "Players found: 2"], "look": room_lines if room_lines is not None else ["Temple", "[Exits: none]", "A healer is here.", "A goblin is here.", "Baker is here.", "Example is here.", "Friend is here."], "consider healer": ["I don't think Mota would approve.", "Don't even think about it."], "consider goblin": ["You can kill a goblin naked and weaponless."], "consider baker": ["The shopkeeper wouldn't like that.", "Don't even think about it."]}
    if heal:
        replies["commands"][0] += "heal        "
        replies["help heal"] = ["HEAL", "List healer services."]
        replies["heal"] = ["The healer says 'I offer the following spells:'", "  light: cure light wounds      10 gold", " Type heal <type> to be healed."]
    client = _ScriptedClient(["<10hp 10m 10mv>"], replies)
    clock = _Clock()
    player = _Player()
    player.name = player_name
    bootstrap = Bootstrapper(None, ["Example"], "Example", channel=CommandChannel(client, timeout_s=1, clock=clock, sleep=clock.sleep), player=player, defer=defer)
    return bootstrap, client, player


class TestNpcBootstrap(unittest.TestCase):
    def test_safe_room_healer_is_identified_by_a_free_service_menu_in_both_modes(self):
        for defer in (True, False):
            with self.subTest(defer=defer):
                bootstrap, client, player = npc_bootstrap(defer=defer, heal=True, room_lines=["By the Temple Altar", "[Exits: south up]", "(White Aura) A healer is here, selling spells.", "Friend is here."])
                client._replies["consider healer"] = ["Not in this room.", "Don't even think about it."]
                knowledge = bootstrap.bootstrap()
                healer = next(being for being in bootstrap.memory.current_beings() if being.kind != "player")
                self.assertEqual((healer.consider_mark, healer.npc_type, healer.attackable), ("room", "healer", False))
                self.assertEqual(client.sent[-2:], ["consider healer", "heal"])
                self.assertEqual((len(knowledge.mobiles), len(knowledge.npcs)), (0, 1))
                self.assertIn("0 mobiles, 1 npcs", knowledge.summary(knowledge))
                journal = bootstrap.memory.session.evidence
                service = journal.records[-1]
                self.assertEqual(service.command, "heal")
                self.assertIn(service.observation_id, bootstrap.memory.session.bootstrap.required_ids)
                plan = KmEvidenceAdapter(player.name).plan(service, journal)
                self.assertEqual(plan.status, "mapped")
                forms = "\n".join(plan.expressions)
                self.assertIn("(som-consider-mark (room)) (som-npc-type (healer))", forms)
                names = WorldFrameNames.from_memory(player.name, bootstrap.memory)
                self.assertIn(names.npc(healer.being_id, healer.name), forms)
                self.assertNotIn(names.mobile(healer.being_id), forms)
                handoff = EvidenceHandoff(bootstrap.memory, player, validate=lambda: None)
                for attempt in range(10):
                    handoff.tick(reason="bootstrap")
                    if bootstrap.memory.session.bootstrap.status == "complete":
                        break
                self.assertEqual(bootstrap.memory.session.bootstrap.status, "complete")
                bootstrap._receive(client._replies["look"], "look")
                self.assertEqual((len(knowledge.mobiles), len(knowledge.npcs)), (0, 1))
                restored = WorkingMemory.from_json(json.loads(json.dumps(bootstrap.memory.to_review())))
                restored.observe_commands(["kill"])
                engine = GameplayEngine(bootstrap.channel, restored, knowledge, None)
                self.assertEqual(engine._accepted("kill healer"), "")
                self.assertEqual(engine._readings(), [])

    def test_room_refusal_alone_does_not_turn_a_mobile_into_a_healer(self):
        for heal, response in ((False, []), (True, ["You can't do that here."]), (True, ["The healer says 'I offer the following spells:'"])):
            with self.subTest(heal=heal, response=response):
                bootstrap, client, player = npc_bootstrap(heal=heal, room_lines=["Temple", "[Exits: none]", "A healer is here."])
                client._replies["consider healer"] = ["Not in this room.", "Don't even think about it."]
                client._replies["heal"] = response
                if len(response) == 1 and response[0].endswith("spells:'"):
                    with self.assertRaises(PromptTimeout):
                        bootstrap.bootstrap()
                else:
                    bootstrap.bootstrap()
                healer = bootstrap.memory.current_beings()[0]
                self.assertEqual((healer.consider_mark, healer.npc_type, healer.attackable), ("room", "", None))

    def test_service_speaker_requires_unique_visible_identity(self):
        for occupants, response in ((["A healer is here.", "A healer is here."], "The healer"), (["A healer is here."], "Someone"), (["A healer is here."], "Friend"), (["A healer is here."], "Unknown")):
            with self.subTest(occupants=occupants, response=response):
                bootstrap, client, player = npc_bootstrap(room_lines=["Temple", "[Exits: none]", *occupants, "Friend is here."])
                bootstrap.bootstrap()
                for being in bootstrap.memory.current_beings():
                    if being.kind != "player":
                        being.consider_mark = "room"
                bootstrap.memory.session.pending_action = PendingAction("heal", room_id=bootstrap.memory.session.room.room_id)
                bootstrap._receive([f"{response} says 'I offer the following spells:'", "Type heal <type> to be healed."], "heal")
                self.assertFalse(any(being.npc_type == "healer" for being in bootstrap.memory.current_beings()))

    def test_service_probe_rejects_presence_changes_and_unknown_interleaved_text(self):
        for extra in ("A rat arrives from the north.", "An inexplicable shimmer appears."):
            with self.subTest(extra=extra):
                bootstrap, client, player = npc_bootstrap(heal=True, room_lines=["Temple", "[Exits: none]", "A healer is here."])
                client._replies["consider healer"] = ["Not in this room.", "Don't even think about it."]
                client._replies["heal"].insert(1, extra)
                bootstrap.bootstrap()
                self.assertFalse(any(record.kind == "npc_service" for record in bootstrap.memory.session.evidence.records))
                self.assertFalse(bootstrap.knowledge.npcs)

    def test_selective_mobs_refresh_discovers_the_safe_room_healer(self):
        bootstrap, client, player = npc_bootstrap(heal=True, room_lines=["Temple", "[Exits: none]", "A healer is here."])
        bootstrap.memory.observe_commands(["look", "consider", "heal"])
        client._replies["consider healer"] = ["Not in this room.", "Don't even think about it."]
        bootstrap.bootstrap("mobs")
        self.assertEqual(client.sent, ["who", "look", "consider healer", "heal"])
        self.assertEqual(bootstrap.memory.current_beings()[0].npc_type, "healer")
        self.assertEqual(bootstrap.memory.session.evidence.records[-1].origin, "bootstrap_refresh")

    def test_room_change_during_service_probe_leaves_the_old_encounter_unclassified(self):
        bootstrap, client, player = npc_bootstrap(heal=True, room_lines=["Temple", "[Exits: none]", "A healer is here."])
        client._replies["consider healer"] = ["Not in this room.", "Don't even think about it."]
        exchange = bootstrap._exchange

        def moved(command):
            lines = exchange(command)
            if command == "heal":
                bootstrap.memory.observe_room("New Room", exits=[], beings=[])
            return lines

        with patch.object(bootstrap, "_exchange", side_effect=moved):
            bootstrap.bootstrap()
        self.assertFalse(any(record.payload.get("npc_type") == "healer" for record in bootstrap.memory.session.evidence.records))
        self.assertIsNone(bootstrap.memory.session.pending_action)

    def test_consider_reasons_and_trailers_preserve_marks_without_guessing_mota_service(self):
        cases = [("The shopkeeper wouldn't like that.", "shopkeeper", "shopkeeper"), ("I don't think Mota would approve.", "mota", ""), ("But they look so cute and cuddly...", "pet", "pet"), ("But a puppy looks so cute and cuddly...", "pet", "pet"), ("You don't own that monster.", "charmed", "charmed"), ("Not in this room.", "room", ""), ("Don't even think about it.", "refused", ""), ("You are too stunned to do that.", "refused", "")]
        for text, mark, npc_type in cases:
            with self.subTest(text=text):
                reading = parse_consider("target", [text, "Don't even think about it."], kind="mobile")
                self.assertEqual((reading.consider_mark, reading.npc_type), (mark, npc_type))
                self.assertFalse(reading.estimated)
        for text in ("You can kill Marcus naked and weaponless.", "Marcus is no match for you.", "Marcus looks like an easy kill.", "The perfect match!", "Marcus says 'Do you feel lucky, punk?'.", "Marcus laughs at you mercilessly.", "Death will thank you for your gift."):
            reading = parse_consider("Marcus", [text], kind="npc")
            self.assertEqual(reading.consider_mark, "mobile")
            self.assertEqual(reading.npc_type, "")
            self.assertTrue(reading.estimated)
        conflicting = parse_consider("target", ["The shopkeeper wouldn't like that.", "You can kill target naked and weaponless."], kind="mobile")
        self.assertEqual(conflicting.consider_mark, "shopkeeper")
        self.assertFalse(conflicting.estimated)

    def test_full_bootstrap_classifies_both_look_groups_from_server_consider_in_both_modes(self):
        for defer in (True, False):
            with self.subTest(defer=defer):
                bootstrap, client, player = npc_bootstrap(defer=defer)
                bootstrap.bootstrap()
                self.assertEqual([command for command in client.sent if command.startswith("consider ")], ["consider healer", "consider goblin", "consider baker"])
                beings = {being.name.lower(): being for being in bootstrap.memory.current_beings()}
                self.assertEqual((beings["a healer"].consider_mark, beings["a healer"].attackable), ("mota", False))
                self.assertEqual(beings["a healer"].npc_type, "")
                self.assertEqual((beings["baker"].consider_mark, beings["baker"].npc_type, beings["baker"].attackable), ("shopkeeper", "shopkeeper", False))
                self.assertTrue(beings["a goblin"].attackable)
                self.assertEqual(beings["friend"].consider_mark, "")
                self.assertIsNone(bootstrap.memory.session.pending_action)
                records = [record for record in bootstrap.memory.session.evidence.records if record.kind == "consider"]
                self.assertEqual(len(records), 3)
                self.assertTrue(all(record.payload["target_id"] and record.source_ids for record in records))
                self.assertTrue(all(record.observation_id in bootstrap.memory.session.bootstrap.required_ids for record in records))
                handoff = EvidenceHandoff(bootstrap.memory, player, validate=lambda: None)
                for attempt in range(10):
                    handoff.tick(reason="bootstrap")
                    if bootstrap.memory.session.bootstrap.status == "complete":
                        break
                self.assertEqual(bootstrap.memory.session.bootstrap.status, "complete")

    def test_npc_frames_are_readable_and_protected_beings_are_removed_from_mobile_and_reading_indexes(self):
        bootstrap, client, player = npc_bootstrap()
        bootstrap.bootstrap()
        journal = bootstrap.memory.session.evidence
        last = next(record for record in reversed(journal.records) if record.kind == "consider")
        plan = KmEvidenceAdapter(player.name).plan(last, journal)
        self.assertEqual(plan.status, "mapped")
        output = "\n".join(plan.expressions)
        beings = {being.name.lower(): being for being in bootstrap.memory.current_beings()}
        names = WorldFrameNames.from_memory(player.name, bootstrap.memory)
        self.assertIn("(instance-of (Som-Npc))", output)
        self.assertIn("(som-consider-mark (mota)) (som-npc-type (nil))", output)
        self.assertIn("(som-consider-mark (shopkeeper)) (som-npc-type (shopkeeper))", output)
        for name in ("a healer", "baker"):
            being = beings[name]
            self.assertRegex(names.npc(being.being_id, being.name), r"^\*som-npc-[a-z-]+--[0-9a-f]{24}$")
            mobile_index = next(expression for expression in plan.expressions if "(som-known-mobile " in expression)
            self.assertNotIn(names.mobile(being.being_id), mobile_index)
            self.assertNotIn(names.reading(last.observation_id, being.being_id, being.name), output)
        npc_index = next(expression for expression in plan.expressions if "(som-known-npc " in expression)
        self.assertNotIn(names.npc(beings["friend"].being_id, "Friend"), npc_index)

    def test_without_consider_or_a_complete_room_classification_stays_open(self):
        for kwargs in ({"consider": False}, {"room_lines": ["Temple", "A healer is here."]}):
            bootstrap, client, player = npc_bootstrap(**kwargs)
            bootstrap.bootstrap()
            self.assertFalse(any(command.startswith("consider ") for command in client.sent))
            self.assertTrue(all(being.attackable is None for being in bootstrap.memory.current_beings()))
        bootstrap, client, player = npc_bootstrap()
        client._replies["who"] = []
        bootstrap.bootstrap()
        self.assertFalse(any(command.startswith("consider ") for command in client.sent))

    def test_duplicate_targets_are_not_guessed_or_merged(self):
        bootstrap, client, player = npc_bootstrap(room_lines=["Temple", "[Exits: none]", "A goblin is here.", "A goblin is here."])
        bootstrap.bootstrap()
        self.assertFalse(any(command.startswith("consider ") for command in client.sent))
        goblins = bootstrap.memory.current_beings()
        self.assertEqual(len(goblins), 2)
        self.assertNotEqual(goblins[0].being_id, goblins[1].being_id)
        names = WorldFrameNames.from_memory(player.name, bootstrap.memory)
        self.assertNotEqual(names.npc(goblins[0].being_id, goblins[0].name), names.npc(goblins[1].being_id, goblins[1].name))

    def test_mobs_refresh_also_runs_server_classification(self):
        bootstrap, client, player = npc_bootstrap()
        bootstrap.memory.observe_commands(["look", "consider"])
        bootstrap.bootstrap("mobs")
        self.assertEqual(client.sent, ["who", "look", "consider healer", "consider goblin", "consider baker"])
        self.assertTrue(all(record.origin == "bootstrap_refresh" for record in bootstrap.memory.session.evidence.records))

    def test_room_change_during_consider_does_not_classify_the_old_encounter(self):
        bootstrap, client, player = npc_bootstrap()
        exchange = bootstrap._exchange

        def moved(command):
            lines = exchange(command)
            if command.startswith("consider "):
                bootstrap.memory.observe_room("New Room", exits=[], beings=[])
            return lines

        with patch.object(bootstrap, "_exchange", side_effect=moved):
            bootstrap.bootstrap()
        self.assertEqual([command for command in client.sent if command.startswith("consider ")], ["consider healer"])
        self.assertFalse(any(record.kind == "consider" for record in bootstrap.memory.session.evidence.records))
        self.assertIsNone(bootstrap.memory.session.pending_action)

    def test_protected_beings_cannot_be_attacked_and_classification_survives_checkpoint(self):
        bootstrap, client, player = npc_bootstrap()
        knowledge = bootstrap.bootstrap()
        memory = WorkingMemory.from_json(json.loads(json.dumps(bootstrap.memory.to_review())))
        memory.observe_commands(["kill", "consider"])
        engine = GameplayEngine(bootstrap.channel, memory, knowledge, None)
        self.assertEqual(engine._accepted("kill healer"), "")
        self.assertEqual(engine._accepted("kill baker"), "")
        self.assertEqual([reading.name for reading in engine._readings()], ["A goblin"])

    def test_new_mobile_verdict_clears_old_service_type_and_reenables_mobile_index(self):
        bootstrap, client, player = npc_bootstrap()
        bootstrap.bootstrap()
        baker = next(being for being in bootstrap.memory.current_beings() if being.name == "Baker")
        bootstrap.memory.session.pending_action = PendingAction("consider baker", target_id=baker.being_id)
        record = bootstrap._receive(["You can kill Baker naked and weaponless."], "consider baker")
        bootstrap.memory.session.pending_action = None
        self.assertEqual((baker.consider_mark, baker.npc_type, baker.attackable), ("mobile", "", True))
        plan = KmEvidenceAdapter(player.name).plan(record, bootstrap.memory.session.evidence)
        names = WorldFrameNames.from_memory(player.name, bootstrap.memory)
        self.assertIn(names.mobile(baker.being_id), next(expression for expression in plan.expressions if "(som-known-mobile " in expression))
