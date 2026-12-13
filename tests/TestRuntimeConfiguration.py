import io
import json
import tempfile
import threading
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from som_agentic_player import Agent, AgentConfig, AgentRegistry, AgentRuntime, AuthenticatedContext, RuntimeOperationError
from som_agentic_player.net.rest.AuthClient import AuthClient
from som_agentic_player.net.telnet.PlayerSession import PlayerSession
from som_agentic_player.net.rest.KmAnswer import KmAnswer


MODULE = "som_agentic_player.runtime.RuntimeSession."


class TestRuntimeConfiguration(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.runtimes = []
        self.addCleanup(self._stop)
        self.agent = Agent("agent-id", "Example", "service-account", "ServiceCharacter")
        self.packet = {"id": "account-id", "accountName": self.agent.account_name, "playerCharacterList": [{"id": "character-id", "name": self.agent.character_name, "level": 4}]}
        self.config = AgentConfig("http://auth", "/login", telnet_host="game", telnet_port=6970)
        self.stack.enter_context(patch(MODULE + "load_registry", return_value=AgentRegistry([self.agent])))
        self.stack.enter_context(patch(MODULE + "_km_client"))
        self.player = self.stack.enter_context(patch(MODULE + "KmPlayer"))
        self.player.return_value.name = "Player-service_2daccount-ServiceCharacter"
        self.player.return_value.query.return_value = KmAnswer(True, "(t)", text=";;; Empty player situation\n")
        self.catalog = self.stack.enter_context(patch(MODULE + "ConnectionCatalog.load", side_effect=AssertionError("saved credentials were read")))
        self.checkpoints = self.stack.enter_context(patch(MODULE + "CheckpointStore", side_effect=AssertionError("implicit checkpoint path was used")))
        response = SimpleNamespace(raise_for_status=lambda: None, headers={"Authorization": "host-jwt-token"}, json=lambda: self.packet)
        self.post = Mock(return_value=response)
        self.stack.enter_context(patch(MODULE + "AuthClient", side_effect=lambda base_url, login_path: AuthClient(base_url, login_path, post=self.post)))
        self.telnet = Mock()
        self.telnet.connected = True
        self.sessions = self.stack.enter_context(patch(MODULE + "PlayerSession", side_effect=lambda config, on_line: PlayerSession(config, client=self.telnet)))
        self.engine = Mock()
        self.engine.step.return_value = False
        self.begin = self.stack.enter_context(patch(MODULE + "_begin_play", return_value=self.engine))

    def _stop(self):
        for runtime in self.runtimes:
            runtime.request_stop()
            self.assertIsNotNone(runtime.join(3))

    def _runtime(self, config=None, **kwargs):
        runtime = AgentRuntime(self.agent.name, config or self.config, **kwargs)
        self.runtimes.append(runtime)
        return runtime

    def test_programmatic_start_requires_no_local_files_or_credentials(self):
        runtime = self._runtime()
        runtime.start().result(timeout=2)
        self.assertEqual(runtime.status().state, "running")
        self.assertFalse(runtime.status().logged_on)
        with self.assertRaises(RuntimeOperationError) as caught:
            runtime.connect().result(timeout=2)
        self.assertEqual(caught.exception.code, "connection_not_found")
        self.catalog.assert_not_called()
        self.checkpoints.assert_not_called()
        self.post.assert_not_called()
        self.sessions.assert_not_called()

    def test_password_provider_uses_service_account_and_unchanged_login_wire_contract(self):
        calls = []

        def password(account_name):
            calls.append((account_name, threading.get_ident()))
            return "host-password"

        runtime = self._runtime(credentials_provider=password)
        runtime.start().result(timeout=2)
        self.assertEqual(calls, [])
        reply = runtime.connect().result(timeout=2)
        self.assertIn("Connected as service-account.", reply.message)
        self.assertEqual(calls[0][0], self.agent.account_name)
        self.assertNotEqual(calls[0][1], threading.get_ident())
        self.assertEqual(self.post.call_args.args[0], "http://auth/login")
        self.assertEqual(self.post.call_args.kwargs["json"], {"accountName": self.agent.account_name, "password": "host-password"})
        runtime.logon(self.agent.character_name).result(timeout=2)
        line = self.telnet.send_line.call_args.args[0]
        self.assertEqual(json.loads(line.removeprefix("logon ")), {"accountId": "account-id", "characterId": "character-id", "characterName": self.agent.character_name})
        self.assertNotIn("host-password", line)
        self.assertNotIn("host-jwt-token", line)
        self.assertEqual(self.sessions.call_args.args[0].host, "game")
        self.assertEqual(self.sessions.call_args.args[0].port, 6970)
        review = json.dumps(runtime.memory_review().result(timeout=2))
        events = repr(runtime.poll_events(1024))
        for text in (repr(self.config), review, events, repr(reply)):
            self.assertNotIn("host-password", text)
            self.assertNotIn("host-jwt-token", text)

    def test_injected_credentials_override_even_an_explicit_missing_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            config = AgentConfig("http://auth", "/login", connections_path=Path(directory).resolve() / "missing.json")
            runtime = self._runtime(config, credentials_provider=lambda account: "host-password")
            runtime.start().result(timeout=2)
            runtime.connect().result(timeout=2)
            self.catalog.assert_not_called()

    def test_initial_bootstrap_uses_injected_password_and_service_character(self):
        config = AgentConfig("http://auth", "/login", initial_bootstrap=True)
        password = Mock(return_value="host-password")
        runtime = self._runtime(config, credentials_provider=password)
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            runtime.start().result(timeout=2)
        password.assert_called_once_with(self.agent.account_name)
        self.assertEqual(runtime.status().mode, "idle")
        self.assertTrue(runtime.status().logged_on)
        self.assertFalse(self.begin.call_args.kwargs.get("force", False))
        self.assertEqual(json.loads(self.telnet.send_line.call_args.args[0][6:])["characterName"], self.agent.character_name)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "")

    def test_authenticated_context_skips_password_login_and_detaches_host_data(self):
        context = AuthenticatedContext.from_json(self.packet, auth_base_url="http://AUTH:80/", jwt_token="Bearer host-jwt-token")
        runtime = self._runtime(authenticated_context=context)
        runtime.start().result(timeout=2)
        self.packet["playerCharacterList"].clear()
        context.auth.player_character_list.clear()
        self.assertEqual(runtime.logon(self.agent.character_name).result(timeout=2).message, "Logged on as ServiceCharacter.")
        self.assertTrue(runtime.status().logged_on)
        self.post.assert_not_called()
        self.catalog.assert_not_called()
        self.assertNotIn("host-jwt-token", repr(context))
        self.assertNotIn("host-jwt-token", json.dumps(runtime.memory_review().result(timeout=2)))

    def test_initial_bootstrap_accepts_host_authentication_without_second_login(self):
        context = AuthenticatedContext.from_json(self.packet, auth_base_url="http://auth", jwt_token="host-jwt-token")
        config = AgentConfig("http://auth", "/login", initial_bootstrap=True)
        runtime = self._runtime(config, authenticated_context=context)
        runtime.start().result(timeout=2)
        self.assertTrue(runtime.status().logged_on)
        self.post.assert_not_called()
        self.begin.assert_called_once()

    def test_context_cannot_override_service_account_or_auth_deployment(self):
        for origin, account in (("http://other-auth", self.agent.account_name), ("http://auth", "different-account"), ("http://auth/OtherRealm", self.agent.account_name)):
            with self.subTest(origin=origin, account=account):
                packet = dict(self.packet, accountName=account)
                context = AuthenticatedContext.from_json(packet, auth_base_url=origin, jwt_token="private-token")
                runtime = self._runtime(authenticated_context=context)
                with self.assertRaises(ValueError):
                    runtime.start().result(timeout=2)
                self.assertEqual(runtime.join(2).exit_code, 1)
                self.assertNotIn("private-token", repr(runtime.poll_events(1024)))
        self.post.assert_not_called()
        self.sessions.assert_not_called()

    def test_missing_or_disabled_service_agent_cannot_be_enabled_by_host_auth(self):
        context = AuthenticatedContext.from_json(self.packet, auth_base_url="http://auth")
        for agents, error in (([], KeyError), ([Agent("agent-id", "Example", self.agent.account_name, self.agent.character_name, enabled=False)], ValueError)):
            with self.subTest(error=error), patch(MODULE + "load_registry", return_value=AgentRegistry(agents)):
                runtime = self._runtime(authenticated_context=context)
                with self.assertRaises(error):
                    runtime.start().result(timeout=2)
                runtime.join(2)
        self.player.assert_not_called()
        self.post.assert_not_called()

    def test_invalid_provider_and_ambiguous_auth_sources_fail_before_startup(self):
        context = AuthenticatedContext.from_json(self.packet, auth_base_url="http://auth")
        for kwargs in ({"credentials_provider": "password"}, {"authenticated_context": self.packet}, {"credentials_provider": lambda account: "password", "authenticated_context": context}):
            with self.subTest(kwargs=tuple(kwargs)), self.assertRaises(ValueError):
                AgentRuntime(self.agent.name, self.config, **kwargs)
        self.player.assert_not_called()


if __name__ == "__main__":
    unittest.main()
