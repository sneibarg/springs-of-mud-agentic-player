import unittest
from som_agentic_player import AuthenticatedContext
from som_agentic_player.net.AccountSession import AccountSession
from som_agentic_player.net.rest.ConnectionCatalog import ConnectionCatalog


class TestAuthenticatedContext(unittest.TestCase):
    def test_context_uses_runtime_owned_rest_client_and_keeps_bearer_token_for_rest(self):
        packet = {"id": "account-id", "accountName": "account", "playerCharacterList": [{"id": "character-id", "name": "Character"}]}
        context = AuthenticatedContext.from_json(packet, auth_base_url="http://auth", jwt_token="Bearer private-token")
        account = AccountSession(ConnectionCatalog([]), auth_base_url="http://auth", login_path="/login", telnet_host="game", telnet_port=6969)
        self.assertIn("Connected as account.", account.adopt_authenticated(context, expected_account_name="account"))
        self.assertEqual(account.auth_client.get_auth_headers(), {"Authorization": "Bearer private-token"})
        self.assertIsNot(account.auth, context.auth)
        self.assertIsNone(account.session)
        self.assertIsNone(account.connection)

    def test_context_validation_and_service_comparison(self):
        packet = {"id": "account-id", "accountName": "account", "playerCharacterList": []}
        context = AuthenticatedContext.from_json(packet, auth_base_url="https://AUTH:443/Realm/")
        self.assertTrue(context.matches_service("https://auth/Realm"))
        self.assertFalse(context.matches_service("https://auth/realm"))
        for origin in ("auth", "http://user:private-password@auth", "http://auth:bad", "http://auth?token=private-token", "http://auth:0"):
            with self.subTest(origin=origin), self.assertRaises(ValueError) as caught:
                AuthenticatedContext.from_json(packet, auth_base_url=origin)
            self.assertNotIn("private", str(caught.exception))
        with self.assertRaises(ValueError):
            AuthenticatedContext.from_json(packet, auth_base_url="http://auth", jwt_token="token\r\nAuthorization: bad")


if __name__ == "__main__":
    unittest.main()
