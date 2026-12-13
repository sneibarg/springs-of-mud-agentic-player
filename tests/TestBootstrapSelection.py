import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from som_agentic_player.bootstrap.Bootstrapper import Bootstrapper
from som_agentic_player.cli.ControlProtocol import BOOTSTRAP_BRANCHES
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.channel.CommandChannel import CommandChannel
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.knowledge.WorldKnowledge import AreaRecord, PlayerRecord, WorldKnowledge
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.local.RuntimeControl import RuntimeControl
from som_agentic_player.prompt.Prompt import Prompt
from tests.test_bootstrapper import _Clock, _Model, _ScriptedClient
from tests.test_evidence_handoff import _Player


class TestBootstrapSelection(unittest.TestCase):
    def make_bootstrap(self, *, defer=True, player=None, request_prompt=False):
        memory = WorkingMemory()
        memory.observe_commands(["look", "north"])
        knowledge = WorldKnowledge()
        knowledge.remember_area(AreaRecord("Old Area", "Author", "1-5"))
        knowledge.remember_player(PlayerRecord("Friend", 1, "human", "Mag"))
        replies = {"help": ["MOVEMENT", "north"], "commands": ["look        north       "], "help look": ["LOOK", "Look around."], "help north": ["NORTH", "Walk north."], "areas": ["[1-5] Romy: Temple of Mota"], "who": ["[1 human Mag] Example the agent", "Players found: 1"], "look": ["Temple", "A quiet temple.", "[Exits: none]"]}
        client = _ScriptedClient([] if request_prompt else ["<10hp 10m 10mv>"], replies)
        clock = _Clock()
        prompts = {name: Prompt(name=name, model="model", system=name, user="{" + name + "}", json_schema={"type": "object"}, tokens={}) for name in BOOTSTRAP_BRANCHES if name not in {"areas", "who"}}
        model = _Model(lambda body: json.dumps({"categories": [{"name": "movement", "commands": ["north"]}], "commands": ["look", "north"], "missing": False, "topics": [{"keyword": "LOOK", "text": "Help text."}], "items": []}))
        bootstrap = Bootstrapper(None, ["Example"], "Example", channel=CommandChannel(client, clock=clock, sleep=clock.sleep), memory=memory, knowledge=knowledge, defer=defer, prompts=prompts, ollama=model, player=player, request_prompt=request_prompt)
        return bootstrap, client, model

    def test_each_branch_sends_only_its_requests_and_retains_unrelated_knowledge(self):
        expected = {"commands": ["commands", "help look", "help north"], "categories": ["help"], "help": ["help look", "help north"], "areas": ["areas"], "who": ["who"], "look": ["look"], "items": ["look"], "exits": ["look"], "mobs": ["look"]}
        for branch in BOOTSTRAP_BRANCHES:
            with self.subTest(branch=branch):
                bootstrap, client, model = self.make_bootstrap()
                progress = bootstrap.memory.session.bootstrap.to_review()
                knowledge = bootstrap.bootstrap(branch)
                self.assertEqual(client.sent, expected[branch])
                self.assertIs(knowledge, bootstrap.knowledge)
                self.assertIsNotNone(knowledge.area_named("Old Area"))
                self.assertIsNotNone(knowledge.player_named("Friend"))
                self.assertTrue(bootstrap.memory.session.command_available("north"))
                self.assertEqual(bootstrap.memory.session.bootstrap.to_review(), progress)
                self.assertEqual(model.bodies, [])

    def test_model_branches_select_only_the_requested_enrichment(self):
        expected = {"commands": ["categories", "commands", "help", "help"], "categories": ["categories"], "help": ["help", "help"], "areas": [], "who": [], "look": ["look", "items", "exits", "mobs"], "items": ["items"], "exits": ["exits"], "mobs": ["mobs"]}
        for branch in BOOTSTRAP_BRANCHES:
            with self.subTest(branch=branch):
                bootstrap, client, model = self.make_bootstrap(defer=False)
                bootstrap.bootstrap(branch)
                self.assertEqual([body["system"].split("\n")[0] for body in model.bodies], expected[branch])
                self.assertTrue(all(record.origin == "bootstrap_refresh" for record in bootstrap.memory.session.evidence.records))

    def test_help_discovers_commands_when_no_descriptions_exist(self):
        bootstrap, client, model = self.make_bootstrap()
        bootstrap.knowledge.commands.replace([])
        bootstrap.bootstrap("help")
        self.assertEqual(client.sent, ["commands", "help look", "help north"])

    def test_refresh_keeps_existing_full_attempt_and_does_not_publish_completion(self):
        for status in ("not_started", "collecting", "incomplete", "awaiting_acceptance", "complete"):
            with self.subTest(status=status):
                player = _Player()
                bootstrap, client, model = self.make_bootstrap(player=player, request_prompt=True)
                progress = bootstrap.memory.session.bootstrap
                if status != "not_started":
                    progress.begin(player.name)
                    progress.require("missing:1")
                progress.status = status
                before = progress.to_review()
                bootstrap.bootstrap("areas")
                self.assertEqual(client.sent, ["", "areas"])
                self.assertEqual(progress.to_review(), before)
                handoff = EvidenceHandoff(bootstrap.memory, player, validate=lambda: None)
                handoff.tick(reason="bootstrap")
                self.assertFalse(any("som-bootstrap" in expression for expression, timeout in player.calls))

    def test_unknown_branch_does_not_send_or_mutate_progress(self):
        bootstrap, client, model = self.make_bootstrap()
        with self.assertRaises(ValueError):
            bootstrap.bootstrap("unknown")
        self.assertEqual(client.sent, [])
        self.assertEqual(bootstrap.memory.session.bootstrap.status, "not_started")

    def test_control_dispatches_the_branch_on_the_drive_thread_without_changing_mode(self):
        for branch in BOOTSTRAP_BRANCHES:
            with self.subTest(branch=branch):
                control = PlayerControl()
                self.assertEqual(control.handle("bootstrap " + branch), "Bootstrap.")
                calls = []

                def refresh(selected):
                    calls.append((selected, threading.current_thread()))
                    control.stop()

                control.drive(lambda: self.fail("Unexpected play"), on_bootstrap=refresh)
                self.assertEqual(calls, [(branch, threading.current_thread())])
                self.assertEqual(control.mode, "idle")

    def test_socket_adapter_acknowledges_selective_bootstrap_without_waiting(self):
        runtime = Mock()
        runtime.status.return_value = SimpleNamespace(state="running", logged_on=True)
        future = runtime.submit.return_value
        future.done.return_value = False
        self.assertEqual(RuntimeControl(runtime).handle("bootstrap areas"), "Bootstrap.")
        future.result.assert_not_called()
        runtime.status.return_value.logged_on = False
        self.assertEqual(RuntimeControl(runtime).handle("bootstrap areas"), "Log on with an available character before bootstrap.")
