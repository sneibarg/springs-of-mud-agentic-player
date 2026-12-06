import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from som_agentic_player.control.RuntimeOperationError import RuntimeOperationError
from som_agentic_player.net.AccountSession import AccountSession
from som_agentic_player.net.rest.AuthClient import AuthClient
from som_agentic_player.net.rest.AuthResponse import AuthResponse
from som_agentic_player.net.rest.AuthenticatedContext import AuthenticatedContext
from som_agentic_player.net.rest.ConnectionCatalog import ConnectionCatalog
from som_agentic_player.net.rest.SavedConnection import SavedConnection, obfuscate_password


class TestSavedProfileAuthentication(unittest.TestCase):
    def setUp(self):
        self.auth = AuthResponse.from_json({"id": "account-id", "accountName": "example", "playerCharacterList": []})
        self.client = Mock(jwt_token=None)
        self.client.login.return_value = self.auth
        self.factory = Mock(return_value=self.client)
        self.profiles = [SavedConnection(name="Local", server_url="http://localhost:8169", account_name="example", telnet_host=None, telnet_port=None, obfuscated_password=obfuscate_password("test-only")), SavedConnection(name="Fallback", server_url="", account_name="example", telnet_host=None, telnet_port=None, obfuscated_password=obfuscate_password("test-only")), SavedConnection(name="Other", server_url="http://other.example:8169", account_name="example", telnet_host=None, telnet_port=None, obfuscated_password=obfuscate_password("test-only"))]
        self.account = AccountSession(ConnectionCatalog(self.profiles), auth_base_url="http://configured.example:8169", login_path="/api/auth/login", telnet_host="game", telnet_port=6969, auth_client_factory=self.factory)

    def test_selected_profile_chooses_auth_url_and_effective_deployment(self):
        self.account.connect("Local", strict=True)
        self.factory.assert_called_once_with("http://localhost:8169")
        self.client.login.assert_called_once_with("example", "test-only")
        self.assertEqual(self.account.auth_base_url, "http://localhost:8169")
        self.assertIs(self.account.connection, self.profiles[0])
        self.assertFalse(self.account.logged_on)

    def test_missing_profile_url_and_ephemeral_credentials_use_configured_fallback(self):
        self.account.connect("Local", strict=True)
        self.account.connect("Fallback", strict=True)
        self.factory.assert_called_with("http://configured.example:8169")
        self.account.connect("Local", strict=True)
        self.account.connect_credentials("example", "test-only", strict=True)
        self.factory.assert_called_with("http://configured.example:8169")
        self.assertEqual(self.account.auth_base_url, "http://configured.example:8169")
        self.assertIsNone(self.account.connection)

    def test_failed_profile_change_preserves_previous_authentication_and_deployment(self):
        self.account.connect("Local", strict=True)
        failed = Mock()
        failed.login.side_effect = RuntimeError("private detail")
        self.factory.return_value = failed
        with self.assertRaises(RuntimeOperationError) as caught:
            self.account.connect("Other", strict=True)
        self.assertEqual(caught.exception.code, "authentication_failed")
        self.assertNotIn("private detail", str(caught.exception))
        self.assertEqual(self.account.auth_base_url, "http://localhost:8169")
        self.assertIs(self.account.auth, self.auth)
        self.assertIs(self.account.connection, self.profiles[0])

    def test_injected_context_remains_bound_to_configured_service(self):
        self.account.connect("Local", strict=True)
        context = AuthenticatedContext("http://configured.example:8169", self.auth)
        self.account.adopt_authenticated(context, expected_account_name="example")
        self.factory.assert_called_with("http://configured.example:8169")
        self.assertEqual(self.account.auth_base_url, "http://configured.example:8169")
        self.assertIsNone(self.account.connection)
        with self.assertRaisesRegex(ValueError, "another auth service"):
            self.account.adopt_authenticated(AuthenticatedContext("http://other.example:8169", self.auth), expected_account_name="example")

    def test_profile_login_uses_human_wire_payload_and_login_route(self):
        response = Mock(headers={}, status_code=200)
        response.json.return_value = {"id": "account-id", "accountName": "example", "playerCharacterList": []}
        post = Mock(return_value=response)
        self.account._auth_client_factory = lambda base: AuthClient(base, "/api/auth/login", post=post)
        reply = self.account.connect("Local", strict=True)
        post.assert_called_once_with("http://localhost:8169/api/auth/login", json={"accountName": "example", "password": "test-only"}, timeout=10.0)
        self.assertNotIn("test-only", reply)
        self.assertIsNone(self.account.auth_client.jwt_token)

    def test_profile_endpoint_rejects_embedded_credentials_without_auth_request(self):
        invalid = SavedConnection(name="Invalid", server_url="http://user:private-value@service", account_name="example", telnet_host=None, telnet_port=None, obfuscated_password=obfuscate_password("test-only"))
        self.account.catalog = ConnectionCatalog([invalid])
        with self.assertRaises(RuntimeOperationError) as caught:
            self.account.connect("Invalid", strict=True)
        self.assertEqual(caught.exception.code, "authentication_failed")
        self.assertNotIn("private-value", str(caught.exception))
        self.factory.assert_not_called()
        self.assertEqual(self.account.auth_base_url, "http://configured.example:8169")
