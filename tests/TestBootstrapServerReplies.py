import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.bootstrap.BootstrapExchange import BootstrapExchange
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from tests.test_bootstrapper import _Model
from tests.test_session_evidence import _bootstrap


_LOOK = ["By the Temple Altar", "\t\tYou are by the temple altar in the northern end of the Temple of Mota.", "A huge altar made from white polished marble is standing in front of you and", "behind it is a ten foot tall sitting statue of Odin, the King of the Gods.", "The back of the altar opens into a a beautiful atrium, above which can be", "seen a rainbow.", "    A pit for sacrifices is in front of the altar.", "Fizban the Fabulous is here.", "(White Aura) A healer is here, selling spells.", ""]
_EXITS = ["Obvious exits:", "South - The Temple of Mota"]
_PROMPT = "<188hp 115m 142mv>"


class TestBootstrapServerReplies(unittest.TestCase):
    def test_look_review_preserves_room_details_without_copying_the_help_catalog(self):
        response = json.dumps({"name": "Invented room", "description": "Invented description", "exits": ["north"], "items": [{"name": "pit", "line": "A pit for sacrifices is in front of the altar.", "source": "object"}], "beings": [{"name": "Fizban the Fabulous", "kind": "npc"}]})
        bootstrap, client = _bootstrap(defer=False, model=_Model(lambda body: response))
        for index in range(250):
            bootstrap.knowledge.remember_command(f"command{index}", help_text="Long unrelated help. " * 100)
        bootstrap._receive(["[60 Human IMP] Fizban the Fabulous", "Players found: 1"], "who")
        lines = _LOOK + _EXITS
        bootstrap._observe_room(lines)
        source = bootstrap._room_evidence
        bootstrap._send_room_prompts(lines, names=("look",))
        record = bootstrap.memory.session.evidence.records[-1]
        self.assertNotIn("commands", record.payload)
        self.assertEqual(record.payload["applied_fields"], ["items"])
        reply = PlayerControl(memory=bootstrap.memory).handle("evidence review " + record.observation_id)
        detail = json.loads(reply)
        self.assertLess(len(reply), 16000)
        self.assertEqual(detail["frame_lines"], [response])
        self.assertEqual(detail["sources"][0]["payload"], source.payload)
        self.assertEqual(detail["sources"][1]["lines"], lines)
        self.assertEqual(source.payload["room"]["name"], "By the Temple Altar")
        self.assertIn("seen a rainbow.", source.payload["room"]["description"])
        self.assertEqual(source.payload["room"]["exits"], ["south"])
        self.assertEqual({being["kind"] for being in source.payload["beings"] if being["name"] == "Fizban"}, {"player"})
        room = bootstrap.memory.room_by_id(bootstrap.memory.session.room.room_id)
        self.assertEqual(room.name, "By the Temple Altar")
        self.assertEqual(room.exits, ["south"])
        self.assertIn("pit", [item.name for item in room.items])
        command_record = bootstrap.observations.enrich("commands", "{}", source_id=source.observation_id, applied=True)
        self.assertEqual(len(command_record.payload["commands"]), 250)

    def test_look_without_autoexits_collects_explicit_exits_and_keeps_both_raw_sources(self):
        bootstrap, client = _bootstrap(replies={"commands": ["look        help        exits       dirt        "], "help exits": ["EXITS", "List exits."], "help dirt": [""], "look": _LOOK, "exits": _EXITS, "who": ["[1 human Mag] Example the agent", "[60 Human IMP] Fizban the Fabulous", "Players found: 2"]})
        knowledge = bootstrap.bootstrap()
        self.assertEqual(client.sent[-2:], ["look", "exits"])
        self.assertEqual(bootstrap.memory.session.bootstrap.status, "awaiting_acceptance")
        self.assertEqual(knowledge.room.name, "By the Temple Altar")
        self.assertEqual(bootstrap.memory.session.room.exits, ["south"])
        self.assertTrue(bootstrap.memory.session.room.current)
        self.assertEqual(len(bootstrap.memory.current_beings()), 2)
        self.assertTrue(knowledge.help_for("dirt").missing)
        journal = bootstrap.memory.session.evidence
        record = bootstrap._room_evidence
        combined = next(item for item in journal.records if item.observation_id == record.source_ids[0])
        sources = [item for item in journal.records if item.observation_id in combined.source_ids]
        self.assertEqual([item.command for item in sources], ["look", "exits"])
        self.assertEqual(sources[0].lines, tuple(_LOOK))
        self.assertEqual(sources[1].lines, tuple(_EXITS))
        self.assertTrue(record.payload["complete"])

    def test_complete_empty_help_is_missing_evidence_and_is_not_sent_to_ollama(self):
        model = _Model(lambda body: json.dumps({"categories": [], "commands": ["look", "help"], "missing": True, "topics": [], "items": []}))
        bootstrap, client = _bootstrap(defer=False, model=model, replies={"help look": [""]})
        knowledge = bootstrap.bootstrap()
        self.assertTrue(bootstrap.memory.session.bootstrap.stages["help"])
        self.assertEqual(bootstrap.memory.session.bootstrap.status, "awaiting_acceptance")
        self.assertTrue(knowledge.help_for("look").missing)
        self.assertEqual(knowledge.help_for("look").raw, "")
        self.assertTrue(all(body["user"].strip() for body in model.bodies))
        records = [record for record in bootstrap.memory.session.evidence.records if record.kind == "help" and record.command == "help look"]
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0].payload["missing"])
        self.assertIn(records[0].observation_id, bootstrap.memory.session.bootstrap.required_ids)

    def test_invalid_or_header_only_exits_do_not_establish_a_complete_room(self):
        for exits in (["You cannot see anything."], ["Obvious exits:"]):
            with self.subTest(exits=exits):
                bootstrap, client = _bootstrap(replies={"commands": ["look        exits"], "help exits": ["EXITS", "List exits."], "look": _LOOK, "exits": exits})
                bootstrap.bootstrap()
                self.assertFalse(bootstrap.memory.session.bootstrap.stages["look"])
                self.assertFalse(bootstrap.memory.session.room.current)
                self.assertEqual(bootstrap.memory.session.bootstrap.status, "incomplete")

    def test_closed_room_explicit_none_is_complete(self):
        bootstrap, client = _bootstrap(replies={"commands": ["look        exits"], "help exits": ["EXITS", "List exits."], "look": _LOOK, "exits": ["Obvious exits:", "None."]})
        bootstrap.bootstrap()
        self.assertTrue(bootstrap.memory.session.bootstrap.stages["look"])
        self.assertEqual(bootstrap.memory.session.room.exits, [])

    def test_model_room_prompt_includes_only_captured_look_and_exit_text(self):
        model = _Model(lambda body: json.dumps({"categories": [], "commands": ["look", "help", "exits"], "missing": True, "topics": [], "items": []}))
        bootstrap, client = _bootstrap(defer=False, model=model, replies={"commands": ["look        help        exits"], "help exits": ["EXITS", "List exits."], "look": _LOOK, "exits": _EXITS})
        bootstrap.bootstrap()
        request = next(body for body in model.bodies if body["system"] == "look")
        self.assertEqual(request["user"], "\n".join(_LOOK + _EXITS))

    def test_room_change_between_look_and_exits_invalidates_the_combination(self):
        bootstrap, client = _bootstrap(replies={"commands": ["look        exits"], "help exits": ["EXITS", "List exits."], "look": _LOOK, "exits": _EXITS})
        original_send = client.send_line

        def send_line(command):
            if command == "exits":
                bootstrap.observations.receive(["Elsewhere", "[Exits: none]"], "look", origin="gameplay")
            original_send(command)

        client.send_line = send_line
        bootstrap.bootstrap()
        self.assertFalse(bootstrap.memory.session.bootstrap.stages["look"])
        self.assertFalse(bootstrap.memory.session.room.current)

    def test_repeated_healer_notices_during_keepalive_do_not_grow_transferable_backlog(self):
        bootstrap, client = _bootstrap()
        bootstrap.bootstrap()
        journal = bootstrap.memory.session.evidence
        pending = {record.observation_id for record in journal.pending()}
        before = len(journal.records)
        for tick in range(20):
            client._pending.extend(["The healer utters the words 'judicandus dies'.", "You feel better!", "", _PROMPT])
            bootstrap.channel._clock.now += 31
            self.assertTrue(bootstrap.keepalive.tick())
        self.assertEqual({record.observation_id for record in journal.pending()}, pending)
        new = journal.records[before:]
        self.assertTrue(new)
        self.assertTrue(all(record.kind == "server_response" and not record.transferable for record in new))
        self.assertTrue(any(record.payload.get("background_notification") for record in new))
        self.assertFalse(bootstrap.memory.session.observation_lines)

    def test_unknown_unsolicited_text_remains_eligible_and_is_not_hidden_as_a_notice(self):
        bootstrap, client = _bootstrap()
        client._pending = ["A distant bell tolls.", _PROMPT]
        BootstrapExchange(bootstrap.channel, bootstrap.observations).exchange("help look")
        self.assertTrue(any(record.transferable for record in bootstrap.memory.session.evidence.records))

    def test_area_catalog_is_not_misclassified_as_ambient_speech_or_unclassified_events(self):
        bootstrap, client = _bootstrap()
        bootstrap.bootstrap()
        journal = bootstrap.memory.session.evidence
        record = next(record for record in journal.records if record.kind == "listed_areas")
        self.assertTrue(all(event["kind"] == "command_output" for event in record.payload["events"]))
        self.assertEqual(KmEvidenceAdapter("Player-account-Example").plan(record, journal).status, "mapped")
