from uuid import uuid4

from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.SessionIdentity import SessionIdentity
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.net.rest.KmPlayer import KmPlayer
from som_agentic_player.knowledge.PlayerSituation import PlayerSituation
from som_agentic_player.km.KmReader import KmSymbol, parse


class SessionBinding:
    """Guard the active login around every production action and player KM call."""

    def __init__(self, account, agent, player, memory):
        self.account = account
        self.agent = agent
        self.player = player
        self.memory = memory
        self.name = player.name
        self.identity = None
        self.connection = account.session
        self.authentication = account.auth
        self._validate_login()

    def _validate_login(self) -> None:
        account = self.account
        if account.session is not self.connection or account.auth is not self.authentication:
            raise KmError("The login connection changed during binding")
        auth = account.auth
        character = account.character
        if not account.logged_on or auth is None or character is None or not auth.id or not character.id:
            raise KmError("Handoff requires an authenticated account and selected character IDs")
        if not self.agent.enabled or auth.account_name.lower() != self.agent.account_name.lower() or character.name.lower() != self.agent.character_name.lower():
            raise KmError("Active login does not match the enabled agent")
        try:
            configured = auth.character_named(self.agent.character_name)
        except LookupError as exc:
            raise KmError("Configured character is absent from the authenticated character list") from exc
        if configured.id != character.id or configured.name.lower() != character.name.lower():
            raise KmError("Selected character does not match the authenticated character list")
        expected = KmPlayer(None, self.agent.account_name, self.agent.character_name).name
        if self.name != expected or self.player.name != expected:
            raise KmError("KM player does not match the configured agent identity")
        if not account.session.client.connected:
            raise KmError("The bound game connection is disconnected")

    def prepare(self) -> None:
        self._validate_login()
        current = self.memory.session
        for previous in self.memory.prior_sessions:
            if previous.recovery_pending:
                self.validate_history(previous)
        identity = current.identity
        if identity is not None and identity.connection is self.account.session and identity.authentication is self.account.auth:
            self.identity = identity
            self.guard()
            return
        if identity is not None or current.evidence.records:
            if identity is not None and current.evidence.pending():
                current.recovery_pending = True
                self.validate_history(current)
            self.memory.prior_sessions.append(current)
            self.memory.session = PlaySession()

    def validate_history(self, session) -> None:
        self._validate_login()
        identity = session.identity
        account = self.account
        connection = account.connection
        host = connection.telnet_host if connection and connection.telnet_host else account.telnet_host
        port = connection.telnet_port if connection and connection.telnet_port is not None else account.telnet_port
        world_key = f"{account.auth_base_url.rstrip('/').lower()}|{host.lower()}:{port}"
        if identity is None or (identity.agent_id, identity.agent_name, identity.account_id, identity.character_id, identity.player_name, identity.world_key) != (self.agent.id, self.agent.name, account.auth.id, account.character.id, self.name, world_key):
            raise KmError("Recovered evidence does not match the authenticated player and deployment")

    def activate(self) -> None:
        self._validate_login()
        if not self.memory.session.last_prompt:
            raise KmError("A playing prompt is required before binding session evidence")
        if self.identity is None:
            account = self.account
            connection = account.connection
            host = (connection.telnet_host if connection and connection.telnet_host else account.telnet_host)
            port = (connection.telnet_port if connection and connection.telnet_port is not None else account.telnet_port)
            world_key = f"{account.auth_base_url.rstrip('/').lower()}|{host.lower()}:{port}"
            stream_id = self.memory.session.evidence.stream_id or uuid4().hex
            self.memory.session.evidence.stream_id = stream_id
            self.identity = SessionIdentity(self.agent.name, self.agent.id, account.auth.id, account.auth.account_name, account.character.id, account.character.name, self.name, stream_id, world_key, account.session, account.auth)
            self.memory.session.identity = self.identity
        self.guard()
        self.memory.checkpoint()

    def guard(self) -> None:
        self._validate_login()
        identity = self.identity
        account = self.account
        if identity is None or self.memory.session.identity is not identity or identity.connection is not account.session or identity.authentication is not account.auth:
            raise KmError("The active connection no longer owns this session")
        if (identity.agent_name, identity.agent_id, identity.account_id, identity.character_id, identity.player_name) != (self.agent.name, self.agent.id, account.auth.id, account.character.id, self.name):
            raise KmError("The bound session identity changed")
        connection = account.connection
        host = connection.telnet_host if connection and connection.telnet_host else account.telnet_host
        port = connection.telnet_port if connection and connection.telnet_port is not None else account.telnet_port
        if identity.world_key != f"{account.auth_base_url.rstrip('/').lower()}|{host.lower()}:{port}":
            raise KmError("The bound game deployment changed")

    def assert_expression(self, expression: str, *, timeout_s: float = 1.0):
        self.guard()
        answer = self.player.assert_expression(expression, timeout_s=timeout_s)
        self.guard()
        return answer

    def query(self, expression: str, *, timeout_s: float | None = None):
        self.guard()
        answer = self.player.query(expression, timeout_s=timeout_s)
        self.guard()
        return answer

    def read_situation(self) -> PlayerSituation:
        """Read selected-login knowledge before any bootstrap can replace its marker."""
        self._validate_login()
        answer = self.player.query(PlayerSituation.query(self.name))
        self._validate_login()
        if not answer.ok or answer.errors or answer.incomplete:
            raise KmError(answer.message or "; ".join(answer.errors) or "Player situation query failed")
        try:
            if parse(answer.answer) not in {(KmSymbol("t"),), KmSymbol("t")} or not answer.text.strip():
                raise ValueError("Player situation query returned no complete assertion document")
            return PlayerSituation.from_text(self.name, answer.text)
        except (ValueError, TypeError) as exc:
            raise KmError(f"Invalid player situation: {exc}") from exc

    def save(self, *, timeout_s: float = 1.0):
        self.guard()
        result = self.player.save(timeout_s=timeout_s)
        self.guard()
        return result
