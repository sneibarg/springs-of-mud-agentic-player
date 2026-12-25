import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from tests.test_evidence_handoff import _bound
from tests.test_gameplay_engine import _QueueClient, _channel
from tests.test_km_evidence_adapter import _room_record
from som_agentic_player.cli.__main__ import USAGE, main
from som_agentic_player.cli.ControlProtocol import TRAINING_USAGE, UNKNOWN_COMMAND, accepted_command
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.control.RuntimeOperationError import RuntimeOperationError
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.knowledge.AssertionValue import AssertionValue
from som_agentic_player.knowledge.PlayerSituation import PlayerSituation
from som_agentic_player.knowledge.SituationAssertion import SituationAssertion
from som_agentic_player.knowledge.SituationFrame import SituationFrame
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.TrainingState import TrainingState
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.observe.MemoryObservation import parse_score
from som_agentic_player.observe.ObservationPipeline import ObservationPipeline
from som_agentic_player.observe.TrainingReader import read_training, unique_service_being
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.play.GameplayProposal import GameplayProposal
from som_agentic_player.play.TrainingGameplay import TrainingGameplay
from som_agentic_player.runtime.RuntimeSession import RuntimeSession
from som_agentic_player.session.RuntimeCheckpoint import RuntimeCheckpoint
from som_agentic_player.util.SharedUtil import SharedUtil


PROMPT = "<30hp 20m 100mv>"
_COMMANDS = ("look", "score", "practice", "train", "scan", "north")


def ready(lines=None):
    memory, knowledge = WorkingMemory(), WorldKnowledge()
    pipeline = ObservationPipeline(memory, knowledge)
    memory.observe_commands(list(_COMMANDS))
    pipeline.receive(lines or ["Temple", "[Exits: north]", "Adept is here."], "look", origin="gameplay", prompt=PROMPT)
    client = _QueueClient()
    engine = GameplayEngine(_channel(client), memory, knowledge, None)
    return memory, knowledge, pipeline, client, engine


def answer(memory, pipeline, command, lines):
    memory.session.pending_action = PendingAction(command, room_id=memory.session.room.room_id)
    pipeline.receive(lines, command, origin="gameplay", prompt=PROMPT)


def counted(memory, practices, trains, level):
    memory.session.note_score(level, 0, 1000, 30, 30, "standing")
    memory.session.training.note_counts(practices, trains, level)


def service(name, npc_type, mark="room"):
    return {"being_id": "Being-" + name, "name": name, "kind": "npc", "npc_type": npc_type, "room_id": "R1", "attackable": False, "consider_mark": mark}


class TestTraining(unittest.TestCase):
    def test_shared_grammar_accepts_only_the_training_switch(self):
        for text, command in (("training", "training"), ("  TRAINING  ON ", "training on"), ("Training OFF", "training off")):
            self.assertEqual(accepted_command(text), command)
        for text in ("training food", "training on now", "practice", "train", "training on off"):
            self.assertIsNone(accepted_command(text))

    def test_cli_forwards_training_and_rejects_it_before_a_socket(self):
        output = StringIO()
        with patch("som_agentic_player.cli.__main__.ControlClient") as client, redirect_stdout(output):
            client.return_value.invoke.return_value = "Training seeking."
            self.assertEqual(main(["training", "ON"]), 0)
            client.return_value.invoke.assert_called_once_with("training ON")
        self.assertIn("Training seeking.", output.getvalue())
        self.assertIn(TRAINING_USAGE, USAGE)
        self.assertIn("training", PlayerControl.GREETING)
        rejected = StringIO()
        with patch("som_agentic_player.cli.ControlClient.socket.socket", side_effect=AssertionError("socket opened")), redirect_stderr(rejected):
            self.assertEqual(main(["training", "food"]), 2)
        self.assertEqual(rejected.getvalue().strip(), UNKNOWN_COMMAND)

    def test_status_and_cancel_preserve_mode_and_stored_rooms(self):
        memory, knowledge, pipeline, client, engine = ready()
        control = PlayerControl(memory=memory)
        state = memory.session.training
        state.remember("practitioner", "guild", "Adept")
        state.remember("trainer", "yard", "Master")
        state.note_counts(2, 1, 1)
        self.assertEqual(control.handle("training"), "Training off.")
        self.assertEqual(control.handle("training on"), "Training seeking. 2 practices, 1 trains. Found practitioner and trainer.")
        self.assertEqual(control.mode, "idle")
        self.assertEqual((state.practitioner_room_id, state.trainer_room_id), ("guild", "yard"))
        self.assertFalse(state.practice_listed)
        control.handle("play")
        self.assertEqual(control.handle("training off"), "Training off.")
        self.assertEqual(control.mode, "play")
        self.assertEqual(state.practitioner_room_id, "guild")
        self.assertEqual(client.sent, [])
        logged_off = PlayerControl(memory=WorkingMemory(), account=SimpleNamespace(logged_on=False))
        self.assertEqual(logged_off.handle("training on"), "Log on with an available character before training.")

    def test_runtime_request_requires_the_logged_on_character(self):
        session = RuntimeSession("Agent", None, lambda *args: None)
        session.account = SimpleNamespace(logged_on=False)
        with self.assertRaises(RuntimeOperationError) as caught:
            session.invoke("training on")
        self.assertEqual(caught.exception.code, "not_logged_on")
        session.agent = SimpleNamespace(account_name="account", character_name="Example")
        session.account = SimpleNamespace(logged_on=True, character=SimpleNamespace(name="Other"), auth=SimpleNamespace(account_name="account"))
        with self.assertRaises(RuntimeOperationError) as caught:
            session.invoke("training on")
        self.assertEqual(caught.exception.code, "identity_mismatch")

    def test_session_roundtrip_keeps_seeking_and_legacy_payloads_stay_idle(self):
        state = TrainingState()
        state.request("on")
        state.remember("practitioner", "guild", "Adept")
        state.remember("trainer", "yard", "Master")
        state.note_counts(2, 1, 4)
        session = PlaySession(training=state)
        restored = PlaySession.from_json(SharedUtil.camel_keys(json.loads(json.dumps(session.to_review()))))
        self.assertEqual(restored.to_review(), session.to_review())
        self.assertEqual(TrainingState.from_json({}).request_status, "idle")
        review = PlaySession().to_review()
        del review["training"]
        self.assertEqual(PlaySession.from_json(review).training.request_status, "idle")
        with self.assertRaises(ValueError):
            TrainingState.from_json({"request_status": "later"})

    def test_reader_separates_lists_confirmation_and_absence(self):
        listed = read_training("practice", ["dodge  40%  parry  100%", "You have 5 practice sessions left."])
        self.assertEqual((listed.role, listed.absent_role, listed.practices, listed.practice_listed, listed.skills), ("", "", 5, True, (("dodge", 40), ("parry", 100))))
        empty = read_training("practice dodge", ["You have no practice sessions left."])
        self.assertEqual((empty.role, empty.practices, empty.practice_exhausted), ("", 0, True))
        self.assertEqual(read_training("practice", ["You can't do that here."]).absent_role, "")
        missing = read_training("practice dodge", ["You can't do that here."])
        self.assertEqual(missing.absent_role, "practitioner")
        unknown = read_training("practice dodge", ["You can't practice that."])
        self.assertEqual((unknown.role, unknown.skipped_skill, unknown.spent_practice), ("practitioner", "dodge", ""))
        learned = read_training("practice dodge", ["You are already learned at dodge."])
        self.assertEqual((learned.role, learned.skipped_skill, learned.spent_practice), ("practitioner", "dodge", ""))
        trained = read_training("train", ["You have 3 training sessions.", "You can train: hp mana str."])
        self.assertEqual((trained.role, trained.trains, trained.train_stats, trained.train_listed), ("trainer", 3, ("hp", "mana", "str"), True))
        nothing = read_training("train", ["You have nothing left to train, you hot babe!"])
        self.assertTrue(nothing.train_exhausted and nothing.train_nothing_left and nothing.role == "trainer")
        spent = read_training("train hp", ["Your durability increases!"])
        self.assertTrue(spent.spent_train and spent.role == "trainer")
        self.assertEqual(read_training("train", ["You can't do that here."]).absent_role, "trainer")

    def test_one_eligible_nonplayer_can_take_the_service_role(self):
        memory = WorkingMemory()
        memory.session.room.current = True
        memory.session.room.room_id = "R1"
        adept = memory.remember_npc("Adept", room_id="R1")
        memory.session.room.occupant_ids.append(adept.being_id)
        self.assertIs(unique_service_being(memory), adept)
        other = memory.remember_npc("Guildmaster", room_id="R1")
        memory.session.room.occupant_ids.append(other.being_id)
        self.assertIsNone(unique_service_being(memory))
        memory.session.room.occupant_ids.remove(other.being_id)
        adept.npc_type = "healer"
        self.assertIsNone(unique_service_being(memory))
        adept.npc_type = ""
        adept.consider_mark = "shopkeeper"
        self.assertIsNone(unique_service_being(memory))

    def test_replies_bind_one_nonplayer_and_keep_both_rooms(self):
        memory, knowledge, pipeline, client, engine = ready()
        state = memory.session.training
        answer(memory, pipeline, "practice", ["dodge  40%", "You have 2 practice sessions left."])
        being = memory.current_beings()[0]
        self.assertEqual(being.npc_type, "")
        self.assertEqual(state.practitioner_room_id, "")
        self.assertEqual((state.practices, state.practice_listed), (2, True))
        answer(memory, pipeline, "practice dodge", ["You have no practice sessions left."])
        self.assertEqual(being.npc_type, "")
        self.assertTrue(state.practice_exhausted)
        state.practices = 1
        state.practice_exhausted = False
        answer(memory, pipeline, "practice dodge", ["You practice dodge."])
        self.assertEqual((being.npc_type, being.attackable, state.practitioner_room_id, state.practices), ("practitioner", False, memory.session.room.room_id, 0))
        answer(memory, pipeline, "train", ["You have 1 training sessions.", "You can train: hp mana."])
        self.assertEqual(being.npc_type, "trainer")
        self.assertEqual((state.practitioner_room_id, state.trainer_room_id, state.train_stats), (memory.session.room.room_id, memory.session.room.room_id, ["hp", "mana"]))
        state.remember("practitioner", memory.session.room.room_id, being.name)
        answer(memory, pipeline, "practice dodge", ["You can't do that here."])
        self.assertEqual(state.practitioner_room_id, "")
        self.assertTrue(state.absent_for(memory.session.room.room_id, "practitioner"))
        self.assertEqual(state.trainer_room_id, memory.session.room.room_id)

    def test_several_nonplayers_do_not_receive_a_service_room(self):
        memory, knowledge, pipeline, client, engine = ready(["Temple", "[Exits: north]", "Adept is here.", "Guildmaster is here."])
        answer(memory, pipeline, "practice dodge", ["You practice dodge."])
        self.assertTrue(all(being.npc_type == "" for being in memory.current_beings()))
        self.assertEqual(memory.session.training.practitioner_room_id, "")

    def test_level_text_clears_counts_and_a_later_score_replaces_them(self):
        memory, knowledge, pipeline, client, engine = ready()
        state = memory.session.training
        state.remember("practitioner", "guild", "Adept")
        state.note_counts(2, 1, 1)
        pipeline.receive(["You raise a level!!"], "", origin="gameplay", prompt=PROMPT)
        self.assertIsNone(state.practices)
        self.assertEqual(state.practitioner_room_id, "guild")
        pipeline.receive(["You raise a level!!", "You are Example the novice, level 2, 17 years old (1 hours).", "You need 2000 exp to level.", "You have 3 practices and 2 training sessions."], "", origin="gameplay", prompt=PROMPT)
        self.assertEqual((state.practices, state.trains, state.counts_level), (3, 2, 2))

    def test_service_frames_keep_last_room_and_reject_practicer(self):
        journal = WorkingMemory().session.evidence
        practitioner = _room_record(journal, beings=[service("Adept", "practitioner")])
        text = "\n".join(KmEvidenceAdapter("Player").plan(practitioner, journal).expressions)
        self.assertIn("(som-npc-type (practitioner))", text)
        self.assertIn("(som-mobile-last-room ", text)
        self.assertNotIn("(instance-of (Som-Mobile))", text)
        trainer = _room_record(journal, beings=[service("Master", "trainer")])
        trained = "\n".join(KmEvidenceAdapter("Player").plan(trainer, journal).expressions)
        self.assertIn("(som-npc-type (trainer))", trained)
        self.assertIn("(som-mobile-last-room ", trained)
        healer = _room_record(journal, beings=[service("Cleric", "healer")])
        self.assertNotIn("som-mobile-last-room", "\n".join(KmEvidenceAdapter("Player").plan(healer, journal).expressions))
        refused = _room_record(journal, beings=[service("Adept", "practicer")])
        rejected = KmEvidenceAdapter("Player").plan(refused, journal)
        self.assertEqual(rejected.status, "unsupported")
        self.assertIn("Invalid NPC consider classification", rejected.unmapped)
        self.assertFalse(rejected.expressions)

    def test_seeking_scores_then_trains_before_explore(self):
        memory, knowledge, pipeline, client, engine = ready()
        memory.session.explore.enable("cautious")
        memory.session.training.request("on")
        client.on_send["score"] = ["You are Example the novice, level 1, 17 years old (0 hours).", "You have 30/30 hit, 100/100 mana, 100/100 movement.", "You need 1000 exp to level.", "You have 2 practices and 1 training sessions", "You are standing.", PROMPT]
        client.on_send["train"] = ["You have 1 training sessions.", "You can train: hp mana.", PROMPT]
        self.assertEqual(engine.step(), "score")
        self.assertEqual((memory.session.training.practices, memory.session.training.trains), (2, 1))
        self.assertEqual(engine.step(), "train")
        being = memory.current_beings()[0]
        self.assertEqual((being.npc_type, being.attackable, memory.session.training.trainer_room_id), ("trainer", False, memory.session.room.room_id))
        self.assertEqual(client.sent, ["score", "train"])

    def test_known_room_spends_one_practice_and_confirms_the_frame(self):
        memory, knowledge, pipeline, client, engine = ready()
        state = memory.session.training
        here = memory.session.room.room_id
        state.request("on")
        state.remember("practitioner", here, "Adept")
        state.remember("trainer", here, "Adept")
        counted(memory, 1, 1, 1)
        state.practice_listed = True
        state.skills = [{"name": "dodge", "percent": 40}, {"name": "parry", "percent": 100}]
        state.train_listed = True
        state.train_stats = ["hp"]
        client.on_send["practice dodge"] = ["You practice dodge.", PROMPT]
        client.on_send["train hp"] = ["Your durability increases!", PROMPT]
        self.assertEqual(engine.step(), "practice dodge")
        record = next(record for record in memory.session.evidence.records if record.kind == "npc_service")
        text = "\n".join(KmEvidenceAdapter("Player").plan(record, memory.session.evidence).expressions)
        self.assertIn("(som-npc-type (practitioner))", text)
        self.assertIn("(som-mobile-last-room ", text)
        self.assertNotIn("(instance-of (Som-Mobile))", text)
        self.assertEqual(state.practices, 0)
        self.assertEqual(engine.step(), "train hp")
        self.assertEqual(state.trains, 0)
        self.assertIsNone(engine.training.choose())
        self.assertEqual(state.request_status, "complete")

    def test_zero_counts_finish_without_searching_for_either_npc(self):
        memory, knowledge, pipeline, client, engine = ready()
        state = memory.session.training
        state.request("on")
        counted(memory, 0, 0, 1)
        self.assertIsNone(engine.training.choose())
        self.assertEqual(state.request_status, "complete")
        self.assertEqual(client.sent, [])

    def test_ambiguous_room_lets_explore_continue(self):
        memory, knowledge, pipeline, client, engine = ready(["Temple", "[Exits: north]", "Adept is here.", "Guildmaster is here."])
        memory.session.explore.enable("cautious")
        memory.session.training.request("on")
        counted(memory, 2, 1, 1)
        self.assertIsNone(engine.training.choose())
        self.assertEqual(engine._choose(), "scan north")

    def test_level_change_scores_then_routes_to_the_stored_practitioner(self):
        memory, knowledge, pipeline, client, engine = ready()
        state = memory.session.training
        state.request("on")
        state.remember("practitioner", "guild", "Adept")
        state.remember("trainer", "yard", "Master")
        counted(memory, 1, 1, 1)
        state.invalidate_counts()
        self.assertEqual(engine.training.choose().command, "score")
        self.assertEqual(state.practitioner_room_id, "guild")
        counted(memory, 3, 2, 2)
        seen = []
        engine.training.learned = SimpleNamespace(route_to=lambda destination: seen.append(destination) or GameplayProposal("north"))
        proposal = engine.training.choose()
        self.assertEqual((proposal.command, seen), ("north", ["guild"]))
        self.assertTrue(proposal.training_context)
        engine.training.learned = SimpleNamespace(route_to=lambda destination: GameplayProposal())
        waiting = engine.training.choose()
        self.assertEqual(waiting.command, "")
        self.assertIn("practitioner", state.reason)

    def test_stored_situation_and_prior_session_restore_both_rooms(self):
        memory, knowledge, pipeline, client, engine = ready()
        room = memory.remember_room("Guildhall", room_id="guild")
        names = WorldFrameNames.from_memory("Player", memory)
        knowledge.situation = PlayerSituation("Player", (SituationFrame("*Adept", (SituationAssertion("*Player", "*Adept", "som-npc-type", (AssertionValue("symbol", "practitioner"),)), SituationAssertion("*Player", "*Adept", "som-mobile-last-room", (AssertionValue("reference", names.room(room.room_id)),)))),))
        memory.session.training.request("on")
        engine.training.choose()
        self.assertEqual(memory.session.training.practitioner_room_id, "guild")
        bound, account, agent, player, binding = _bound()
        bound.session.training.remember("practitioner", "guild", "Adept")
        bound.session.training.remember("trainer", "yard", "Master")
        restored, restored_knowledge = RuntimeCheckpoint.capture(agent, bound).restore()
        restored.session.room.observe("Square", ["north"], room_id="square")
        restored.session.room.presence_complete = True
        restored.observe_commands(list(_COMMANDS))
        restored.session.training.request("on")
        counted(restored, 2, 1, 1)
        seen = []
        play = TrainingGameplay(restored, restored_knowledge or WorldKnowledge(), SimpleNamespace(route_to=lambda destination: seen.append(destination) or GameplayProposal("north")))
        self.assertEqual(play.choose().command, "north")
        self.assertEqual(seen, ["guild"])
        self.assertEqual((restored.session.training.practitioner_room_id, restored.session.training.trainer_room_id), ("guild", "yard"))
