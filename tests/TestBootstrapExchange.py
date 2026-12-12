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

    def test_queued_notifications_without_a_prompt_do_not_delay_the_next_command(self):
        bootstrap, client = _bootstrap()
        client._pending.extend(["You are thirsty.", "You are hungry."])
        bootstrap.channel._sleep = lambda seconds: self.fail("Queued notifications must not wait for another prompt")
        bootstrap.bootstrap()
        async_records = [record for record in bootstrap.memory.session.evidence.records if record.origin == "bootstrap_async"]
        raw = [record for record in async_records if record.kind == "server_response"]
        self.assertEqual(len(raw), 1)
        self.assertEqual(raw[0].lines, ("You are thirsty.", "You are hungry."))
        self.assertFalse(raw[0].payload["complete"])
        self.assertFalse(raw[0].transferable)
        self.assertEqual(raw[0].payload["prompt"], "")
        self.assertEqual(client.sent[0], "commands")
        self.assertEqual(bootstrap.memory.session.bootstrap.status, "awaiting_acceptance")
        self.assertFalse(bootstrap.memory.session.observation_lines)
        self.assertFalse(bootstrap.memory.session.observation_source_ids)

    def test_unknown_queued_text_without_a_prompt_is_retained_without_blocking(self):
        bootstrap, client = _bootstrap()
        client._pending.extend(["A distant bell tolls."])
        bootstrap.channel._sleep = lambda seconds: self.fail("Unsolicited text must not wait for another prompt")
        knowledge = bootstrap.bootstrap()
        raw = next(record for record in bootstrap.memory.session.evidence.records if record.origin == "bootstrap_async")
        self.assertEqual(raw.lines, ("A distant bell tolls.",))
        self.assertFalse(raw.payload["complete"])
        self.assertFalse(raw.transferable)
        self.assertEqual(knowledge.help_for("look").raw, "LOOK\nLook around.")
        self.assertFalse(bootstrap.memory.session.observation_lines)

    def test_model_bootstrap_reads_every_help_page_despite_promptless_notifications(self):
        names = ["affects", "afk", "alia", "alias", "answer", "areas", "auction", "autoassist", "autoexit", "autogold", "autolist", "autoloot", "autosac", "autosplit", "backstab", "bash", "berserk", "brandish", "brief", "bug", "buy", "cast", "changes", "channels"]
        pages = {"commands": ["".join(f"{name:<12}" for name in names[index:index + 6]) for index in range(0, len(names), 6)]}
        pages.update({f"help {name}": [name.upper(), f"Help for {name}."] for name in names})
        bootstrap, client = _bootstrap(defer=False, replies=pages)
        notifications = ["You are thirsty.", "You are hungry.", "A distant bell tolls."]

        def answer(body):
            client._pending.extend(notifications)
            if body["system"] == "categories":
                return json.dumps({"categories": [{"name": "information", "commands": names}]})
            if body["system"] == "commands":
                return json.dumps({"commands": names})
            return json.dumps({"missing": False, "topics": []})

        bootstrap._ollama = _Model(answer)
        bootstrap.channel._sleep = lambda seconds: self.fail("Promptless notifications must not delay a command")
        knowledge = bootstrap.bootstrap()

        self.assertEqual(client.sent, ["help", "commands"] + [f"help {name}" for name in names] + ["areas", "who", "look"])
        self.assertEqual(bootstrap.memory.session.bootstrap.status, "awaiting_acceptance")
        self.assertTrue(all(knowledge.help_for(name).raw == f"{name.upper()}\nHelp for {name}." for name in names))
        raw = [record for record in bootstrap.memory.session.evidence.records if record.origin == "bootstrap_async" and record.kind == "server_response" and not record.payload.get("ignored_bootstrap_needs")]
        self.assertEqual(len(raw), len(names) + 2)
        self.assertTrue(all(record.lines == ("A distant bell tolls.",) and not record.payload["complete"] and not record.transferable for record in raw))
        ignored = [record for record in bootstrap.memory.session.evidence.records if record.payload.get("ignored_bootstrap_needs")]
        self.assertEqual(len(ignored), len(names) + 2)
        self.assertTrue(all(record.observation_id not in bootstrap.memory.session.evidence.review.reasons for record in ignored))
        self.assertFalse(bootstrap.memory.session.observation_lines)
        self.assertFalse(bootstrap.memory.session.observation_source_ids)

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

    def test_restore_verification_does_not_wait_for_promptless_notifications(self):
        bootstrap, client = _bootstrap()
        client._pending.extend(["You are thirsty.", "You are hungry."])
        bootstrap.channel._sleep = lambda seconds: self.fail("Restored availability must not wait for unsolicited prompts")
        restore_commands(bootstrap.channel, bootstrap.memory, WorldKnowledge())
        self.assertEqual(client.sent, ["commands"])
        self.assertEqual([command.name for command in bootstrap.memory.session.available_commands.records()], ["look", "help"])
        raw = next(record for record in bootstrap.memory.session.evidence.records if record.origin == "restore_async")
        self.assertEqual(raw.lines, ("You are thirsty.", "You are hungry."))
        self.assertFalse(raw.payload["complete"])
        self.assertFalse(bootstrap.memory.session.observation_lines)

    def test_incomplete_requested_help_still_times_out_without_another_send(self):
        bootstrap, client = _bootstrap(replies={"help look": ["LOOK", "An incomplete help page."]})
        original_send = client.send_line

        def send_line(command):
            original_send(command)
            if command == "help look":
                client._pending.pop()

        client.send_line = send_line
        with self.assertRaises(PromptTimeout):
            bootstrap.bootstrap()
        self.assertEqual(client.sent, ["commands", "help look"])
        self.assertEqual(bootstrap.memory.session.bootstrap.status, "incomplete")
        self.assertIsNone(bootstrap.knowledge.help_for("look"))
        raw = [record for record in bootstrap.memory.session.evidence.records if record.kind == "server_response"][-1]
        self.assertEqual(raw.command, "help look")
        self.assertEqual(raw.lines, ("LOOK", "An incomplete help page."))
        self.assertFalse(raw.payload["complete"])
