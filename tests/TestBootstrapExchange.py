import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.channel.PlayError import AuthenticationRejected, PromptTimeout
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.play.CommandAvailability import restore_commands
from tests.test_bootstrapper import _Model
from tests.test_session_evidence import _bootstrap


_PROMPT = "<188hp 115m 142mv>"
_HEALER = ["The healer utters the words 'judicandus eugzagz'.", "You feel fully refreshed!", "", _PROMPT]


class TestBootstrapExchange(unittest.TestCase):
    def test_model_bootstrap_keeps_queued_and_inflight_healer_frames_out_of_pages(self):
        bootstrap, client = _bootstrap(defer=False)
        client._pending.extend(_HEALER)
        for command in client._replies:
            client._replies[command] = _HEALER + client._replies[command]

        def answer(body):
            # A model request takes long enough for unsolicited output to queue.
            client._pending.extend(_HEALER)
            if body["system"] == "categories":
                return json.dumps({"categories": [{"name": "information", "commands": ["look", "help"]}]})
            if body["system"] == "commands":
                return json.dumps({"commands": ["look", "help"]})
            return json.dumps({"missing": False, "topics": []})

        bootstrap._ollama = _Model(answer)
        knowledge = bootstrap.bootstrap()

        self.assertEqual(client.sent, ["help", "commands", "help look", "help help", "areas", "who", "look"])
        self.assertEqual(bootstrap.memory.session.bootstrap.status, "awaiting_acceptance")
        self.assertEqual([command.name for command in bootstrap.memory.session.available_commands.records()], ["look", "help"])
        self.assertEqual(knowledge.help_for("look").raw, "LOOK\nLook around.")
        self.assertEqual([area.name for area in knowledge.areas.values()], ["Temple"])
        self.assertEqual(knowledge.player_named("Example").name, "Example")
        self.assertEqual(knowledge.room.name, "Temple")
        records = bootstrap.memory.session.evidence.records
        asynchronous = [record for record in records if record.origin == "bootstrap_async"]
        self.assertGreater(len(asynchronous), 7)
        self.assertTrue(all(record.observation_id not in bootstrap.memory.session.bootstrap.required_ids for record in asynchronous))
        self.assertTrue(any(record.lines and record.lines[0] == _HEALER[0] for record in asynchronous))

    def test_help_index_cannot_satisfy_a_command_list_request(self):
        bootstrap, client = _bootstrap(replies={"commands": ["MOVEMENT                            GROUP", "north south east west up down       follow group gtell split", "COMBAT", "OTHER", _PROMPT, "look          help"]})
        bootstrap.bootstrap()
        self.assertEqual([command.name for command in bootstrap.memory.session.available_commands.records()], ["look", "help"])
        self.assertEqual(client.sent.count("commands"), 1)
        self.assertFalse(any(name in client.sent for name in ("help movement", "help group", "help combat", "help other")))

    def test_only_unsolicited_frames_timeout_without_sending_later_commands(self):
        bootstrap, client = _bootstrap(replies={"commands": _HEALER[:-1]})
        with self.assertRaises(PromptTimeout):
            bootstrap.bootstrap()
        self.assertEqual(client.sent, ["commands"])
        self.assertEqual(bootstrap.memory.session.bootstrap.status, "incomplete")
        self.assertFalse(bootstrap.memory.session.bootstrap.stages["commands"])
        self.assertFalse(bootstrap.memory.session.available_commands.records())
        self.assertTrue(any(record.origin == "bootstrap_async" and record.lines and record.lines[0] == _HEALER[0] for record in bootstrap.memory.session.evidence.records))

    def test_queued_fragment_is_closed_before_sending_the_next_command(self):
        bootstrap, client = _bootstrap()
        client._pending.extend(_HEALER[:-1])
        original_sleep = bootstrap.channel._sleep

        def close_fragment(seconds):
            self.assertEqual(client.sent, [])
            original_sleep(seconds)
            client._pending.append(_PROMPT)

        bootstrap.channel._sleep = close_fragment
        bootstrap.bootstrap()
        async_records = [record for record in bootstrap.memory.session.evidence.records if record.origin == "bootstrap_async"]
        raw = [record for record in async_records if record.kind == "server_response"]
        self.assertFalse(raw[0].payload["complete"])
        self.assertTrue(raw[1].payload["complete"])
        self.assertIn(raw[0].observation_id, raw[1].source_ids)
        self.assertFalse(bootstrap.memory.session.observation_lines)

    def test_unclosed_queued_fragment_times_out_before_any_send(self):
        bootstrap, client = _bootstrap()
        client._pending.extend(["The healer utters the word 'candusima'."])
        with self.assertRaises(PromptTimeout):
            bootstrap.bootstrap()
        self.assertEqual(client.sent, [])
        self.assertTrue(bootstrap.memory.session.observation_lines)

    def test_paged_help_still_sends_only_its_continuation(self):
        bootstrap, client = _bootstrap(replies={"help look": _HEALER + ["LOOK", "First page.", "[Hit Enter to continue]"], "": ["Second page."]})
        # The scripted client normally appends a prompt after every send. A
        # paged response has its closing prompt only after the continuation.
        original_send = client.send_line

        def send_line(command):
            original_send(command)
            if command == "help look":
                client._pending.pop()

        client.send_line = send_line
        knowledge = bootstrap.bootstrap()
        self.assertEqual(client.sent.count("help look"), 1)
        self.assertEqual(client.sent.count(""), 1)
        self.assertEqual(knowledge.help_for("look").raw, "LOOK\nFirst page.\nSecond page.")

    def test_authentication_rejection_after_unsolicited_frame_stops_collection(self):
        bootstrap, client = _bootstrap(replies={"commands": _HEALER + ["ERROR: Authentication failed."]})
        with self.assertRaises(AuthenticationRejected):
            bootstrap.bootstrap()
        self.assertEqual(client.sent, ["commands"])
        raw = [record for record in bootstrap.memory.session.evidence.records if record.kind == "server_response"][-1]
        self.assertEqual(raw.command, "commands")
        self.assertEqual(raw.lines, ("ERROR: Authentication failed.",))
        self.assertFalse(raw.payload["complete"])

    def test_restore_verification_uses_the_same_unsolicited_frame_filter(self):
        bootstrap, client = _bootstrap(replies={"commands": _HEALER + ["look          help"]})
        client._pending.extend(_HEALER)
        knowledge = WorldKnowledge()
        restore_commands(bootstrap.channel, bootstrap.memory, knowledge)
        self.assertEqual(client.sent, ["commands"])
        self.assertEqual([command.name for command in bootstrap.memory.session.available_commands.records()], ["look", "help"])
        self.assertTrue(any(record.origin == "restore_async" for record in bootstrap.memory.session.evidence.records))
