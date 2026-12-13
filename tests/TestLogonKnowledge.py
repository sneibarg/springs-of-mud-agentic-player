import json
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

from som_agentic_player import Agent, AgentConfig, AgentRegistry, AgentRuntime, AuthenticatedContext, RuntimeOperationError
from som_agentic_player.knowledge.PlayerSituation import PlayerSituation
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.net.rest.KmSaveResult import KmSaveResult
from tests.test_bootstrapper import _ScriptedClient
from tests.test_evidence_handoff import _Player
from tests.TestSituationKnowledge import SITUATION_TEXT


MODULE = "som_agentic_player.runtime.RuntimeSession."


class TestLogonKnowledge(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.config = AgentConfig("http://auth", "/login", defer_bootstrap=True)
        self.agent = Agent("agent-id", "Agent", "account", "Example")
        self.context = AuthenticatedContext.from_json({"id": "account-id", "accountName": "account", "playerCharacterList": [{"id": "character-id", "name": "Example"}, {"id": "other-id", "name": "Other"}]}, auth_base_url=self.config.auth_base_url)
        self.player = _Player()
        self.player.ensure = Mock()
        self.player.save = Mock(return_value=KmSaveResult(True, "*" + self.player.name, "/server/player.km"))
        self.player.query = Mock(return_value=KmAnswer(True, "(t)", text=SITUATION_TEXT))
        self.sessions = []
        self.stack.enter_context(patch(MODULE + "load_registry", return_value=AgentRegistry([self.agent])))
        self.stack.enter_context(patch(MODULE + "KmPlayer", return_value=self.player))
        self.stack.enter_context(patch(MODULE + "_km_client", return_value=None))
        self.stack.enter_context(patch(MODULE + "_load_prompts", return_value={}))
        self.stack.enter_context(patch(MODULE + "PlayerSession", side_effect=self.new_session))
        self.runtime = AgentRuntime("Agent", self.config, authenticated_context=self.context)
        self.addCleanup(self.stop)
        self.runtime.start().result(timeout=2)

    def new_session(self, *args, **kwargs):
        client = _ScriptedClient(["Welcome.", "<10hp 10m 10mv>"], {"areas": ["[1-5] Romy: Temple"], "commands": ["look        north       "]})
        session = SimpleNamespace(client=client, connect=Mock(), logon=Mock(), close=Mock(side_effect=lambda: setattr(client, "connected", False)))
        self.sessions.append(session)
        return session

    def stop(self):
        self.runtime.request_stop()
        self.assertIsNotNone(self.runtime.join(3))

    def test_logon_then_wk_populates_without_play_bootstrap_or_consuming_login(self):
        self.assertEqual(self.runtime.logon("Example").result(timeout=2).message, "Logged on as Example.")
        summary = json.loads(self.runtime.submit("wk").result(timeout=2).message)
        frames = json.loads(self.runtime.submit("wk frames").result(timeout=2).message)
        self.assertEqual(summary["status"], "loaded")
        self.assertEqual(summary["frames"], 8)
        self.assertEqual(frames["items"][1]["reference"], "*Look")
        self.assertEqual(self.runtime.status().mode, "idle")
        self.assertIsNone(self.runtime._session.engine)
        self.assertEqual(self.sessions[0].client.sent, [])
        self.assertEqual(self.sessions[0].client._pending, ["Welcome.", "<10hp 10m 10mv>"])
        self.player.query.assert_called_once_with(PlayerSituation.query(self.player.name))
        self.assertFalse(self.runtime._session.memory.session.commands_observed)
        self.assertFalse(self.runtime._session.memory.session.room.current)

    def test_play_and_selective_bootstrap_reuse_the_logon_snapshot(self):
        self.runtime.logon("Example").result(timeout=2)
        self.runtime.bootstrap("areas").result(timeout=2)
        self.assertEqual(self.player.query.call_count, 1)
        self.assertEqual(self.sessions[0].client.sent, ["areas"])
        self.assertEqual(json.loads(self.runtime.submit("wk").result(timeout=2).message)["frames"], 8)

    def test_play_verifies_commands_without_rereading_the_logon_snapshot(self):
        self.runtime.logon("Example").result(timeout=2)
        with patch("som_agentic_player.play.GameplayEngine.GameplayEngine.step", return_value=False):
            self.runtime.play().result(timeout=2)
            self.runtime.idle().result(timeout=2)
        self.assertEqual(self.player.query.call_count, 1)
        self.assertEqual(self.sessions[0].client.sent, ["commands"])
        self.assertTrue(self.runtime._session.memory.session.command_available("look"))

    def test_relogon_reloads_and_an_unavailable_character_preserves_knowledge(self):
        self.runtime.logon("Example").result(timeout=2)
        previous = self.runtime._session.knowledge
        with self.assertRaises(RuntimeOperationError):
            self.runtime.logon("Missing").result(timeout=2)
        self.assertIs(self.runtime._session.knowledge, previous)
        self.player.query.return_value = KmAnswer(True, "(t)", text=SITUATION_TEXT.replace("Look around.", "Updated help."))
        self.runtime.logon("Example").result(timeout=2)
        self.assertEqual(self.player.query.call_count, 2)
        self.assertIsNot(self.runtime._session.knowledge, previous)
        self.assertEqual(self.runtime._session.knowledge.commands.named("look").help_text, "Updated help.")
        self.sessions[0].close.assert_called_once()

    def test_failed_query_reports_logon_error_without_exposing_old_or_empty_success(self):
        self.runtime.logon("Example").result(timeout=2)
        self.player.query.side_effect = KmError("query unavailable")
        with self.assertRaises(RuntimeOperationError) as caught:
            self.runtime.logon("Example").result(timeout=2)
        self.assertEqual(caught.exception.code, "knowledge_load_failed")
        self.assertEqual(caught.exception.operation, "logon")
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(self.runtime.status().state, "running")
        self.assertEqual(self.runtime.status().mode, "idle")
        self.assertEqual(json.loads(self.runtime.submit("wk").result(timeout=2).message)["status"], "unavailable")
        self.assertEqual(self.sessions[-1].client.sent, [])

    def test_logon_of_another_character_does_not_load_configured_players_knowledge(self):
        self.runtime.logon("Example").result(timeout=2)
        self.runtime.logon("Other").result(timeout=2)
        self.assertEqual(self.player.query.call_count, 1)
        self.assertEqual(json.loads(self.runtime.submit("wk").result(timeout=2).message)["status"], "unavailable")
