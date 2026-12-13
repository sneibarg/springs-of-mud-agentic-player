import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from som_agentic_player.cli.ControlProtocol import MAX_REPLY_BYTES, UNKNOWN_COMMAND, accepted_command, encode_reply, read_reply
from som_agentic_player.cli.__main__ import main
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.control.WorldKnowledgeControl import WorldKnowledgeControl
from som_agentic_player.knowledge.AssertionValue import AssertionValue
from som_agentic_player.knowledge.PlayerSituation import PlayerSituation
from som_agentic_player.knowledge.SituationAssertion import SituationAssertion
from som_agentic_player.knowledge.SituationFrame import SituationFrame
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from tests.TestSituationKnowledge import SITUATION_TEXT


class TestWorldKnowledgeControl(unittest.TestCase):
    def setUp(self):
        self.knowledge = WorldKnowledge()
        self.knowledge.apply_situation(PlayerSituation.from_text("Player-account-Example", SITUATION_TEXT))
        self.browser = WorldKnowledgeControl(self.knowledge)

    def view(self, argument=""):
        return json.loads(self.browser.handle(argument))

    def test_grammar_accepts_navigation_and_preserves_reference_case(self):
        for line in ("wk", "wk help", "wk root", "wk frames", "wk frames 20", "wk frame 0", "wk frame *Look 20", "wk frame Custom-Class", "wk values *Look 0", "wk values 0 1 20", "wk value 0 1 0.1", "wk value 0 1 0.1 4000", "wk follow 0 1 0.1"):
            self.assertEqual(accepted_command(line), line)
        self.assertEqual(accepted_command(" WK FRAME *Look  "), "wk frame *Look")
        for line in ("wk delete", "wk root extra", "wk frames -1", "wk frames 1 extra", "wk frame", "wk frame 0 -1", "wk values 0", "wk values 0 bad", "wk value 0 0", "wk value 0 0 1..2", "wk value 0 0 -1", "wk follow 0 0 0 1", "wk frames 1000000000", "wk values 0 9999999999"):
            with self.subTest(line=line):
                self.assertIsNone(accepted_command(line))
                self.assertEqual(self.browser.handle(line[3:]), UNKNOWN_COMMAND)

    def test_unloaded_and_loaded_empty_situations_are_distinct(self):
        missing = json.loads(WorldKnowledgeControl(None).handle(""))
        self.assertEqual(missing["status"], "unavailable")
        self.assertIn("No KM situation", missing["note"])
        self.assertEqual(missing, json.loads(WorldKnowledgeControl(None).handle("root")))
        self.knowledge.situation = PlayerSituation("Player-account-Example", ())
        self.browser = WorldKnowledgeControl(self.knowledge)
        self.assertEqual(self.view()["status"], "loaded")
        self.assertEqual(self.view("frames")["items"], [])
        self.assertIn("error", self.view("root"))

    def test_summary_frame_listing_and_root_link_to_assertions(self):
        self.assertEqual(self.view()["frames"], 8)
        self.assertIn("wk", self.view("help")["usage"])
        frames = self.view("frames")
        self.assertEqual(frames["items"][1]["reference"], "*Look")
        self.assertEqual(frames["items"][1]["open"], "wk frame 1")
        root = self.view("root")
        self.assertEqual(root["frame_index"], 0)
        self.assertEqual(root["items"][1]["slot"], "som-known-command")
        self.assertEqual(root["items"][1]["open"], "wk values 0 1")
        self.assertEqual(self.view("frame *Look"), self.view("frame 1"))

    def test_nested_values_and_frame_references_can_be_followed(self):
        values = self.view("values 0 1")
        self.assertEqual(values["items"][0]["kind"], "list")
        node = self.view("value 0 1 0")
        self.assertEqual(node["items"][1]["follow"], "wk follow 0 1 0.1")
        reference = self.view("value 0 1 0.1")
        self.assertEqual(reference["value"], "*Look")
        self.assertEqual(reference["back"], "wk value 0 1 0")
        self.assertEqual(self.view("follow 0 1 0.1")["reference"], "*Look")

    def test_unknown_slots_facets_and_literal_value_kinds_are_visible(self):
        unknown = self.view("frame *Unknown")
        self.assertEqual(unknown["items"][2]["facet"], "own_definition")
        self.assertEqual(self.view("frame Custom-Class")["items"][0]["facet"], "member_properties")
        expected = [("0.1", "integer", 0), ("0.2", "symbol", "f"), ("0.3", "nil", None), ("0.5", "text", "nil"), ("0.6", "rational", "1/3")]
        for path, kind, value in expected:
            node = self.view("value *Unknown 0 " + path)
            self.assertEqual((node["kind"], node["value"]), (kind, value))
        self.assertEqual(self.view("value *Unknown 0 0.4")["items"], [])

    def test_frames_assertions_values_and_list_items_are_paged(self):
        values = tuple(AssertionValue("integer", index) for index in range(25))
        assertion = SituationAssertion("*Player-account-Example", "*Big", "custom", values)
        frame = SituationFrame("*Big", tuple(replace(assertion, slot=f"slot-{index}") for index in range(25)))
        self.knowledge.situation = PlayerSituation("Player-account-Example", (frame,) + tuple(SituationFrame(f"*Other{index}", ()) for index in range(24)))
        self.browser = WorldKnowledgeControl(self.knowledge)
        for argument in ("frames", "frame 0", "values 0 0"):
            page = self.view(argument)
            self.assertEqual(len(page["items"]), 20)
            self.assertEqual(page["next_offset"], 20)
            tail = self.view(page["next"][3:])
            self.assertEqual(len(tail["items"]), 5)
            self.assertIsNone(tail["next"])
        listed = replace(assertion, values=(AssertionValue("list", items=values),))
        self.knowledge.situation = PlayerSituation("Player-account-Example", (SituationFrame("*Big", (listed,)),))
        self.browser = WorldKnowledgeControl(self.knowledge)
        page = self.view("value 0 0 0")
        self.assertEqual(page["next"], "wk value 0 0 0 20")
        self.assertEqual(self.view("value 0 0 0 20")["items"][0]["path"], "0.20")

    def test_large_text_can_be_read_completely_without_transport_truncation(self):
        text = ("Help \U0001f422\n" * 40000) + "end"
        assertion = SituationAssertion("*Player-account-Example", "*Big", "help", (AssertionValue("text", text),))
        self.knowledge.situation = PlayerSituation("Player-account-Example", (SituationFrame("*Big", (assertion,)),))
        self.browser = WorldKnowledgeControl(self.knowledge)
        command = "value 0 0 0"
        chunks = []
        while command is not None:
            reply = self.browser.handle(command)
            self.assertLess(len(reply.encode("utf-8")), MAX_REPLY_BYTES)
            data = bytearray(encode_reply(reply))

            def recv(size):
                chunk = bytes(data[:size])
                del data[:size]
                return chunk

            socket = SimpleNamespace(recv=recv)
            page = json.loads(read_reply(socket))
            chunks.append(page["value"])
            command = page["next"][3:] if page["next"] is not None else None
        self.assertEqual("".join(chunks), text)

    def test_bad_targets_and_dangling_references_report_errors_without_mutation(self):
        before = self.knowledge.to_review()
        for command in ("frame 999", "frame *Missing", "values 0 999", "value 0 0 999", "value 0 0 0.0", "follow 0 0 0"):
            self.assertIn("error", self.view(command))
        self.assertEqual(self.knowledge.to_review(), before)
        self.assertEqual(self.view("frames 999")["items"], [])

    def test_frame_indices_support_names_with_spaces(self):
        frame = SituationFrame("a frame with spaces", ())
        self.knowledge.situation = PlayerSituation("Player-account-Example", (frame,))
        self.browser = WorldKnowledgeControl(self.knowledge)
        self.assertEqual(self.view("frame 0")["reference"], frame.reference)

    def test_player_control_uses_current_provider_and_preserves_mode(self):
        current = [None]
        control = PlayerControl(knowledge_provider=lambda: current[0])
        self.assertEqual(json.loads(control.handle("wk"))["status"], "unavailable")
        current[0] = self.knowledge
        self.assertEqual(json.loads(control.handle("wk frames"))["total"], 8)
        self.assertEqual(control.mode, "idle")
        control.handle("play")
        self.assertEqual(json.loads(control.handle("wk root"))["frame_index"], 0)
        self.assertEqual(control.mode, "play")

    def test_cli_sends_navigation_and_refuses_invalid_shapes_before_transport(self):
        with patch("som_agentic_player.cli.ControlClient.ControlClient.invoke", return_value="{}") as invoke:
            with redirect_stdout(StringIO()):
                self.assertEqual(main(["wk", "frame", "*Look"]), 0)
            invoke.assert_called_once_with("wk frame *Look")
        with patch("som_agentic_player.cli.ControlClient.socket.socket", side_effect=AssertionError("socket opened")), redirect_stderr(StringIO()):
            self.assertEqual(main(["wk", "value", "0", "0", "-1"]), 2)
