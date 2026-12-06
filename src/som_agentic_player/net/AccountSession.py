import logging

from typing import Callable, Optional
from urllib.parse import urlsplit
from som_agentic_player.control.RuntimeOperationError import RuntimeOperationError

from som_agentic_player.net.rest.AuthClient import AuthClient
from som_agentic_player.net.rest.AuthResponse import AuthResponse
from som_agentic_player.net.rest.AuthenticatedContext import AuthenticatedContext
from som_agentic_player.net.rest.CharacterSummary import CharacterSummary
from som_agentic_player.net.rest.ConnectionCatalog import ConnectionCatalog
from som_agentic_player.net.rest.SavedConnection import SavedConnection
from som_agentic_player.net.telnet.PlayerSession import PlayerSession
from som_agentic_player.net.telnet.TelnetClient import TelnetConfig


logger = logging.getLogger(__name__)


class AccountSession:
    """Connect a saved account, then log on as one of its characters.

    Saved profiles choose the auth service through server_url, matching the UI.
    The caller supplies the fallback auth URL and the login path. Profiles
    also supply the account name, password, and optional telnet endpoint.
    The password is deobfuscated only for the login call. Logon refuses a name that was
    not in the login character list.
    """

    def __init__(self, catalog: ConnectionCatalog, *, auth_base_url: str, login_path: str, telnet_host: str, telnet_port: int, auth_client_factory: Optional[Callable[[str], AuthClient]] = None, session_factory: Optional[Callable[[str, int], PlayerSession]] = None):
        self.catalog = catalog
        self.auth_base_url = _required_text(auth_base_url, "auth_base_url").rstrip("/")
        self._configured_auth_base_url = self.auth_base_url
        self.login_path = _required_text(login_path, "login_path")
        self.telnet_host = _required_text(telnet_host, "telnet_host")
        self.telnet_port = _required_port(telnet_port)
        self._auth_client_factory = auth_client_factory or self._default_auth_client
        self._session_factory = session_factory or self._default_session
        self.connection: Optional[SavedConnection] = None
        self.auth_client: Optional[AuthClient] = None
        self.auth: Optional[AuthResponse] = None
        self.session: Optional[PlayerSession] = None
        self.character: Optional[CharacterSummary] = None

    @property
    def logged_on(self) -> bool:
        return self.session is not None and self.character is not None

    def connect(self, name: str, *, strict: bool = False) -> str:
        cleaned = str(name or "").strip()
        if not cleaned:
            return "Usage: connect <connection-name>"
        try:
            connection = self.catalog.named(cleaned)
        except LookupError as exc:
            if strict:
                raise RuntimeOperationError("connection_not_found", str(exc), operation="connect") from None
            return str(exc)
        password = connection.login_password()
        return self._authenticate(connection.account_name, password, connection=connection, strict=strict)

    def connect_credentials(self, account_name: str, password: str, *, strict: bool = False) -> str:
        """Authenticate ephemeral host credentials without constructing a saved profile."""
        return self._authenticate(account_name, password, strict=strict)

    def _authenticate(self, account_name: str, password: str, *, connection: SavedConnection | None = None, strict: bool = False) -> str:
        if not isinstance(account_name, str) or not account_name.strip() or not isinstance(password, str) or not password:
            if strict:
                raise RuntimeOperationError("credentials_required", "Account name and password are required.", operation="connect")
            return "Account name and password are required."
        auth_base_url = (connection.server_url.strip().rstrip("/") if connection is not None else "") or self._configured_auth_base_url
        try:
            endpoint = urlsplit(auth_base_url)
            if endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.port == 0 or endpoint.username is not None or endpoint.password is not None or endpoint.query or endpoint.fragment or any(character.isspace() or ord(character) < 32 for character in auth_base_url):
                raise ValueError("Authentication endpoint must be an HTTP(S) URL without credentials, query, or fragment")
            client = self._auth_client_factory(auth_base_url)
            auth = client.login(account_name, password)
        except Exception as exc:
            logger.warning("Connect failed: %s", exc.__class__.__name__)
            if strict:
                raise RuntimeOperationError("authentication_failed", f"Connect failed: {exc.__class__.__name__}", operation="connect", retryable=True) from None
            return f"Connect failed: {exc.__class__.__name__}"
        if not client.jwt_token:
            logger.info("Login returned no Authorization token.")
        self.connection = connection
        self.auth_base_url = auth_base_url
        self.auth_client = client
        self.auth = auth
        return _connected_reply(auth)

    def adopt_authenticated(self, context: AuthenticatedContext, *, expected_account_name: str) -> str:
        if not context.matches_service(self._configured_auth_base_url):
            raise ValueError("Authenticated context belongs to another auth service")
        auth = context.snapshot()
        if auth.account_name.lower() != expected_account_name.lower():
            raise ValueError("Authenticated context does not match the configured agent account")
        client = self._auth_client_factory(self._configured_auth_base_url)
        client.auth_data = auth
        client.jwt_token = context.jwt_token
        self.connection = None
        self.auth_base_url = self._configured_auth_base_url
        self.auth_client = client
        self.auth = auth
        return _connected_reply(auth)

    def attach_host(self, host, *, expected_account_name: str, expected_character_name: str) -> None:
        if host.telnet_host.lower() != self.telnet_host.lower() or host.telnet_port != self.telnet_port:
            raise ValueError("Host session belongs to another game endpoint")
        if host.character_name.lower() != expected_character_name.lower():
            raise ValueError("Host session does not match the configured agent character")
        self.adopt_authenticated(host.authentication, expected_account_name=expected_account_name)
        character = self.auth.character_named(expected_character_name)
        if character.id != host.character_id:
            raise ValueError("Host character ID does not match the authenticated character list")
        self.session = host._attach()
        self.character = character

    def list_characters(self) -> str:
        if self.auth is None:
            return "Connect an account before listing characters."
        if not self.auth.player_character_list:
            return "No characters are available."
        lines = ["Available characters:"]
        lines.extend(f"- {character.name}" for character in self.auth.player_character_list)
        return "\n".join(lines)

    def logon(self, name: str, *, strict: bool = False) -> str:
        if self.auth is None:
            if strict:
                raise RuntimeOperationError("not_authenticated", "Connect an account before logon.", operation="logon")
            return "Connect an account before logon."
        cleaned = str(name or "").strip()
        if not cleaned:
            return "Usage: logon <characterName>"
        character = _available_character(self.auth, cleaned)
        if character is None:
            known = ", ".join(item.name for item in self.auth.player_character_list) or "(none)"
            if strict:
                raise RuntimeOperationError("character_unavailable", f"Character '{cleaned}' is not available. Available characters: {known}.", operation="logon")
            return f"Character '{cleaned}' is not available. Available characters: {known}."
        try:
            self._open_session(character)
        except Exception as exc:
            logger.warning("Logon failed: %s", exc.__class__.__name__)
            if strict:
                raise RuntimeOperationError("logon_failed", f"Logon failed: {exc.__class__.__name__}", operation="logon", retryable=True) from None
            return f"Logon failed: {exc.__class__.__name__}"
        return f"Logged on as {character.name}."

    def close(self) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None
        self.character = None

    def _open_session(self, character: CharacterSummary) -> None:
        connection = self.connection
        host = (connection.telnet_host if connection and connection.telnet_host else self.telnet_host)
        port = connection.telnet_port if connection and connection.telnet_port is not None else self.telnet_port
        session = self._session_factory(host, port)
        try:
            session.connect()
            session.logon(self.auth, character.name)
        except Exception:
            session.close()
            raise
        if self.session is not None:
            self.session.close()
        self.session = session
        self.character = character

    def _default_auth_client(self, base_url: str) -> AuthClient:
        return AuthClient(base_url, login_path=self.login_path)

    def _default_session(self, host: str, port: int) -> PlayerSession:
        return PlayerSession(TelnetConfig(host=host, port=port))


def _required_text(value: str, name: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        raise ValueError(f"{name} is required")
    return cleaned


def _connected_reply(auth: AuthResponse) -> str:
    names = ", ".join(character.name for character in auth.player_character_list) or "(none)"
    return f"Connected as {auth.account_name}. Characters: {names}."


def _required_port(value: int) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise ValueError("telnet_port is required") from None
    if not 1 <= port <= 65535:
        raise ValueError("telnet_port is required")
    return port


def _available_character(auth: AuthResponse, name: str) -> Optional[CharacterSummary]:
    target = name.strip().lower()
    for character in auth.player_character_list:
        if character.name.lower() == target:
            return character
    return None
