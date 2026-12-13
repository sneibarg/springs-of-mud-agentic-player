import json
import unittest
from dataclasses import asdict, FrozenInstanceError
from unittest.mock import Mock

from som_agentic_player.knowledge.AssertionValue import AssertionValue
from som_agentic_player.knowledge.PlayerSituation import PlayerSituation
from som_agentic_player.knowledge.SituationAssertion import SituationAssertion
from som_agentic_player.knowledge.SituationFrame import SituationFrame
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.km.KmReader import parse, parse_document
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.runtime.RuntimeSession import _load_player_situation
from tests.test_evidence_handoff import _bound


SITUATION_TEXT = ''';;; Current state of the KB (KM 2.5.45)
(in-situation *Player-account-Example
  (*Player-account-Example has (som-bootstrap (t)) (som-known-command ((:seq *Look *North))) (som-area ((:seq *Temple))) (som-explored-room ((:seq *Room)))))
(in-situation *Player-account-Example
  (*Look has (som-command-name (look)) (som-command-category (information)) (som-command-help ("Look around."))))
(in-situation *Player-account-Example
  (*North has (som-command-name (north)) (som-command-category (movement)) (som-command-help ("Walk north."))))
(in-situation *Player-account-Example
  (*Temple has (som-area-name ("Temple")) (som-area-author ("Romy")) (som-level-low (1)) (som-level-high (5))))
(in-situation *Player-account-Example
  (*Room has (som-place-name ("Old room")) (som-room-exit ((:seq *Exit)))))
(in-situation *Player-account-Example
  (*Exit has (som-exit-direction (north)) (som-requires-open (f)) (som-exit-to (*Room))))
(in-situation *Player-account-Example
  (*Unknown has (som-custom ((:seq 0 f nil () "nil" 1/3 *Room |two words|))) (other-slot ('(arbitrary (nested "text"))))))
(in-situation *Player-account-Example
  (*Unknown has-definition (custom-rule ((if t then *Room else nil)))))
(in-situation *Player-account-Example
  (every Custom-Class has (custom-member ((:seq f)))))
;;; --- end (9 frames written) ---
'''


class TestSituationKnowledge(unittest.TestCase):
    def situation(self, text=SITUATION_TEXT):
        return PlayerSituation.from_text("Player-account-Example", text)

    def test_every_asserted_slot_has_a_typed_immutable_instance(self):
        situation = self.situation()
        self.assertTrue(situation.bootstrap_complete)
        self.assertEqual(len(situation.frames), 8)
        self.assertTrue(all(isinstance(frame, SituationFrame) for frame in situation.frames))
        self.assertTrue(all(isinstance(assertion, SituationAssertion) for assertion in situation.assertions))
        self.assertTrue(all(isinstance(value, AssertionValue) for assertion in situation.assertions for value in assertion.values))
        values = situation.frame("*Unknown").scalar("som-custom").items[1:]
        self.assertEqual([item.kind for item in values], ["integer", "symbol", "nil", "list", "text", "rational", "reference", "symbol"])
        self.assertEqual([item.value for item in values], [0, "f", None, None, "nil", "1/3", "*Room", "two words"])
        self.assertEqual(situation.frame("*Unknown").values("custom-rule", facet="own_definition")[0].kind, "list")
        self.assertTrue(situation.frame("Custom-Class").values("custom-member", facet="member_properties"))
        with self.assertRaises(FrozenInstanceError):
            situation.frames[0].reference = "changed"

    def test_json_round_trip_preserves_all_assertions_and_value_kinds(self):
        situation = self.situation()
        self.assertEqual(PlayerSituation.from_json(json.loads(json.dumps(asdict(situation)))), situation)

    def test_world_knowledge_projects_descriptions_and_keeps_unknown_frames(self):
        knowledge = WorldKnowledge()
        knowledge.apply_situation(self.situation())
        self.assertEqual([command.name for command in knowledge.command_records()], ["look", "north"])
        self.assertEqual(knowledge.commands.named("look").category, "information")
        self.assertEqual(knowledge.help_for("look").text, "Look around.")
        self.assertEqual(knowledge.area_named("Temple").level_range, "1-5")
        self.assertEqual(knowledge.area_named("Temple").author, "Romy")
        self.assertIn("*Unknown", knowledge.situation_frames)
        self.assertIsNone(knowledge.room)
        self.assertEqual(knowledge.players, {})
        self.assertNotIn("situation", knowledge.to_checkpoint())
        self.assertEqual(knowledge.to_review()["situation"], asdict(self.situation()))
        with self.assertRaises(TypeError):
            knowledge.situation_frames["new"] = None

    def test_bad_projection_does_not_partially_replace_existing_knowledge(self):
        knowledge = WorldKnowledge()
        knowledge.apply_situation(self.situation())
        before = knowledge.to_review()
        broken = self.situation(SITUATION_TEXT.replace("(som-level-high (5))", "(som-level-high (0))"))
        with self.assertRaises(ValueError):
            knowledge.apply_situation(broken)
        self.assertEqual(knowledge.to_review(), before)

    def test_malformed_truncated_foreign_and_conflicting_forms_are_rejected(self):
        variants = [SITUATION_TEXT + "(", SITUATION_TEXT.replace("*Player-account-Example", "*Player-other-Other", 1), SITUATION_TEXT.replace("(som-command-name (look))", "(som-command-name look)"), SITUATION_TEXT + "(in-situation *Player-account-Example (*Look has (som-command-name (kill))))", SITUATION_TEXT + "#.(execute-something)"]
        for text in variants:
            with self.subTest(text=text[-80:]), self.assertRaises(ValueError):
                self.situation(text)

    def test_comments_quotes_and_reader_limits_do_not_change_normal_answer_parsing(self):
        forms = parse_document("#| a #| nested |# comment |#\n'(hello \"semi;colon\") ; tail")
        self.assertEqual(str(forms[0][0]), "quote")
        self.assertEqual(forms[0][1][1], "semi;colon")
        with self.assertRaises(ValueError):
            parse("'(hello)")
        with self.assertRaises(ValueError):
            parse_document("#| unclosed")
        with self.assertRaises(ValueError):
            parse_document("(" * 70 + ")" * 70)

    def test_loading_is_scoped_to_the_login_and_does_not_observe_historical_state(self):
        memory, account, agent, player, binding = _bound()
        player.query = Mock(return_value=KmAnswer(True, "(t)", text=SITUATION_TEXT))
        knowledge = WorldKnowledge()
        _load_player_situation(binding, knowledge, account, lambda *args: None)
        player.query.assert_called_once_with(PlayerSituation.query(player.name))
        self.assertFalse(memory.session.commands_observed)
        self.assertFalse(memory.session.room.current)
        self.assertIsNone(memory.session.pending_action)
        _load_player_situation(binding, knowledge, account, lambda *args: None)
        self.assertEqual(player.query.call_count, 1)

    def test_transport_failures_partial_answers_and_identity_changes_are_not_empty_success(self):
        for answer in (KmAnswer(False, "nil"), KmAnswer(True, "(t)", errors=("reasoning failed",)), KmAnswer(True, "(t)", text=SITUATION_TEXT, incomplete=True), KmAnswer(True, "(t)"), KmAnswer(True, "nil", text=SITUATION_TEXT)):
            with self.subTest(answer=answer.answer):
                memory, account, agent, player, binding = _bound()
                player.query = Mock(return_value=answer)
                with self.assertRaises(KmError):
                    binding.read_situation()
        memory, account, agent, player, binding = _bound()

        def changed(expression):
            account.session = object()
            return KmAnswer(True, "(t)", text=SITUATION_TEXT)

        player.query = changed
        with self.assertRaises(KmError):
            binding.read_situation()

    def test_answer_boundary_keeps_printed_assertions_and_rejects_invalid_text(self):
        answer = KmAnswer.from_json({"ok": True, "answer": "(t)", "text": SITUATION_TEXT, "incomplete": False})
        self.assertEqual(answer.text, SITUATION_TEXT)
        with self.assertRaises(ValueError):
            KmAnswer.from_json({"ok": True, "answer": "(t)", "text": []})
