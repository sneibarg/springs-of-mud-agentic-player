import logging

from som_agentic_player.agent.AgentCollection import AgentCollection
from som_agentic_player.agent.AgentConfig import AgentConfig
from som_agentic_player.agent.AgentRegistry import AgentRegistry
from som_agentic_player.control.GameplayOutput import GameplayOutput
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.AccountSession import AccountSession
from som_agentic_player.net.rest.AgentClient import AgentClient
from som_agentic_player.net.rest.AuthClient import AuthClient
from som_agentic_player.net.rest.ConnectionCatalog import ConnectionCatalog
from som_agentic_player.net.rest.KmClient import KmClient, KmError
from som_agentic_player.net.rest.KmPlayer import KmPlayer
from som_agentic_player.net.rest.OllamaClient import OllamaClient
from som_agentic_player.net.rest.PromptClient import PromptClient, PromptStoreError
from som_agentic_player.net.telnet.PlayerSession import PlayerSession
from som_agentic_player.net.telnet.TelnetClient import TelnetConfig
from som_agentic_player.play.Bootstrapper import Bootstrapper
from som_agentic_player.play.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.play.CheckpointStore import CheckpointStore
from som_agentic_player.play.KmPersistence import KmPersistence
from som_agentic_player.play.RecoveryHandoff import RecoveryHandoff
from som_agentic_player.play.RuntimePersistence import RuntimePersistence
from som_agentic_player.play.SessionBinding import SessionBinding
from som_agentic_player.play.CommandChannel import CommandChannel
from som_agentic_player.play.CommandAvailability import restore_commands
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.play.PlayError import PlayError
from som_agentic_player.play.WorldKnowledge import WorldKnowledge
from som_agentic_player.prompt.PromptCollection import PromptCollection

logger = logging.getLogger(__name__)


class RuntimeSession:
    """Worker-owned dependencies, gameplay callbacks, and ordered session cleanup."""

    def __init__(self, agent_name: str, config: AgentConfig, emit):
        self.agent_name = agent_name
        self.config = config
        self.emit = emit
        self.registry = None
        self.agent = None
        self.player = None
        self.catalog = None
        self.output = None
        self.account = None
        self.memory = None
        self.persistence = None
        self.control = None
        self.engine = None
        self._opened = False
        self._closed = False

    def open(self) -> None:
        config = self.config
        self.registry = load_registry(config)
        self.agent = self.registry.require(self.agent_name)
        self.player = KmPlayer(_km_client(config), self.agent.account_name, self.agent.character_name)
        self.player.ensure()
        self.catalog = ConnectionCatalog.load(config.connections_path)
        self.output = GameplayOutput(console=lambda line: self.emit("gameplay", line))
        self.account = AccountSession(self.catalog, auth_base_url=config.auth_base_url, login_path=config.login_path, telnet_host=config.telnet_host, telnet_port=config.telnet_port, auth_client_factory=lambda base_url: AuthClient(base_url, login_path=config.login_path), session_factory=lambda host, port: PlayerSession(TelnetConfig(host=host, port=port), on_line=self.output.write))
        self.memory = WorkingMemory()
        directory = getattr(config, "checkpoint_directory", None)
        if directory is not None:
            store = CheckpointStore(directory)
            checkpoint = store.load(self.agent)
            knowledge = None
            if checkpoint is not None:
                self.memory, knowledge = checkpoint.restore()
            self.persistence = RuntimePersistence(store, self.agent, self.memory, knowledge=knowledge)
        self.control = PlayerControl(memory=self.memory, output=self.output, account=self.account)
        self._opened = True

    def initial_bootstrap(self) -> None:
        if self.config.initial_bootstrap and not _run_initial_bootstrap(self.account, self.catalog, self.agent, self.on_bootstrap, emit=self.emit):
            self.emit("error", "Initial login or bootstrap did not complete; runtime remains idle.")

    def drive(self, on_requests, stop_requested) -> None:
        self.control.drive(self.on_play, on_bootstrap=self.on_bootstrap, on_step=self.on_step, on_maintenance=self.maintain, on_requests=on_requests, connected=lambda: not stop_requested() and (self.account.session is None or self.account.session.client.connected))

    def invoke(self, command: str) -> str:
        verb = command.split(maxsplit=1)[0]
        if verb == "bootstrap" and self.account.logged_on:
            self.on_bootstrap()
            if self.engine is None:
                raise PlayError("Bootstrap could not bind the active login")
            return self.control.BOOTSTRAP_REPLY
        if verb == "play" and self.account.logged_on:
            self.on_play()
            if self.engine is None:
                raise PlayError("Play could not bind the active login")
        if verb in ("connect", "logon"):
            self.control.handle("idle")
            self.maintain(reason="idle")
            previous = (self.account.auth, self.account.session)
            reply = self.control.handle(command)
            if self.account.auth is not previous[0] or self.account.session is not previous[1]:
                self.engine = None
                if self.persistence is not None:
                    self.persistence.exporter = None
            return reply
        return self.control.handle(command)

    def on_play(self) -> None:
        if self.engine is None:
            knowledge = self.persistence.knowledge if self.persistence is not None else None
            self.engine = _begin_play(self.account, self.registry, self.agent, self.config, self.memory, self.player, checkpoint_knowledge=knowledge, emit=self.emit)
            self._attach()

    def on_bootstrap(self):
        self.engine = _begin_play(self.account, self.registry, self.agent, self.config, self.memory, self.player, force=True, emit=self.emit)
        self._attach()
        return self.engine

    def _attach(self) -> None:
        if self.persistence is not None and self.engine is not None:
            self.persistence.attach(self.engine)

    def on_step(self) -> bool:
        if self.engine is None:
            self.on_play()
            return False
        return bool(self.engine.step())

    def maintain(self, reason: str) -> None:
        try:
            if self.engine is not None:
                self.engine.maintain(reason=reason)
            elif reason == "shutdown" and self.memory.session.identity is not None:
                try:
                    binding = SessionBinding(self.account, self.agent, self.player, self.memory)
                    binding.prepare()
                    _handoff(self.memory, binding).tick(reason="shutdown")
                    if self.persistence is not None:
                        self.persistence.exporter = KmPersistence(self.memory, binding, validate=binding.guard)
                except (KmError, LookupError) as exc:
                    logger.warning("Pending bootstrap evidence was not handed off: %s", exc.__class__.__name__)
        finally:
            if self.persistence is not None:
                self.persistence.maintain(reason=reason)

    def close(self) -> tuple[str, ...]:
        if self._closed:
            return ()
        self._closed = True
        failures = []
        operations = [("shutdown maintenance", lambda: self.maintain("shutdown"))] if self._opened else []
        operations.extend((name, resource.stop if name == "control" else resource.close) for name, resource in (("control", self.control), ("output", self.output), ("account", self.account)) if resource is not None)
        for name, operation in operations:
            try:
                operation()
            except BaseException as exc:
                failure = f"{name}: {exc.__class__.__name__}"
                failures.append(failure)
                self.emit("error", failure)
        return tuple(failures)


def _log_message(kind: str, message: str) -> None:
    logger.log(logging.WARNING if kind == "error" else logging.INFO, "%s", message)


def load_registry(config: AgentConfig) -> AgentRegistry:
    client = AgentClient(config.api_base_url, path=config.agents_path)
    source = f"{config.api_base_url}{config.agents_path}"
    collection = AgentCollection.from_documents(client.list(), source)
    return AgentRegistry(collection.agents)


def _open_agent_session(account: AccountSession, catalog: ConnectionCatalog, agent, *, emit=_log_message) -> bool:
    """Connect the saved account for this agent and log on as its character."""
    try:
        connection = catalog.for_account(agent.account_name)
    except LookupError as exc:
        emit("error", str(exc))
        return False
    emit("info", account.connect(connection.name))
    if account.auth is None:
        return False
    emit("info", account.logon(agent.character_name))
    return account.logged_on


def _run_initial_bootstrap(account: AccountSession, catalog: ConnectionCatalog, agent, begin, *, emit=_log_message) -> bool:
    """Log on as the agent, then run bootstrap. A failed logon does not call begin."""
    if not _open_agent_session(account, catalog, agent, emit=emit):
        return False
    return bool(begin())


def _begin_play(account: AccountSession, registry, agent, config, memory, player: KmPlayer | None = None, force: bool = False, checkpoint_knowledge=None, *, emit=_log_message) -> GameplayEngine | None:
    if not account.logged_on:
        emit("error", "Log on with an available character before play.")
        return None
    character = account.character
    if player is not None:
        try:
            player = SessionBinding(account, agent, player, memory)
            player.prepare()
        except (KmError, LookupError) as exc:
            logger.warning("Play identity was not bound: %s", exc)
            emit("error", f"Play identity was not bound: {exc}")
            return None
    if not force and checkpoint_knowledge is not None and checkpoint_knowledge.has_commands():
        knowledge = checkpoint_knowledge
        channel = CommandChannel(account.session.client, replace_existing=config.telnet_replace_existing)
        restore_commands(channel, memory, knowledge, on_prompt=player.activate if player is not None else None, validate=player.guard if player is not None else None)
        emit("info", f"Commands: {len(memory.session.available_commands.records())} verified for this session.")
        return _play_engine(account, config, memory, knowledge, player=player, room_current=False, channel=channel)

    bootstrapper = Bootstrapper(account.session, [item.character_name for item in registry.all()], character.name, memory=memory, replace_existing=config.telnet_replace_existing, prompts=_load_prompts(config, account.auth_client, emit=emit), ollama=OllamaClient(config.ollama_base_url, path=config.ollama_path), defer=config.defer_bootstrap, player=player, request_prompt=force and bool(memory.session.last_prompt), on_prompt=player.activate if player is not None else None, validate=player.guard if player is not None else None)
    knowledge = bootstrapper.bootstrap()
    emit("info", WorldKnowledge.summary(knowledge))
    emit("info", f"Bootstrap: {memory.session.bootstrap.status}.")
    return _play_engine(account, config, memory, knowledge, player=player, room_current=False, channel=bootstrapper.channel)


def _play_engine(account: AccountSession, config: AgentConfig, memory: WorkingMemory, knowledge: WorldKnowledge, *, player: KmPlayer | None = None, room_current: bool, channel: CommandChannel | None = None) -> GameplayEngine:
    """The loop for this login. A bootstrap that just ran already has the current room."""
    channel = channel if channel is not None else CommandChannel(account.session.client, replace_existing=config.telnet_replace_existing)
    km = _km_client(config)
    handoff = _handoff(memory, player) if player is not None else None
    engine = GameplayEngine(channel, memory, knowledge, km, goal=config.level_goal, room_current=room_current, player=player, handoff=handoff)
    engine.maintain(reason="bootstrap")
    return engine


def _handoff(memory, binding):
    if any(session.recovery_pending for session in memory.prior_sessions):
        return RecoveryHandoff(memory, binding)
    return EvidenceHandoff(memory, binding, validate=binding.guard)


def _km_client(config: AgentConfig) -> KmClient:
    return KmClient(config.km_base_url, query_path=config.km_query_path, assertions_path=config.km_assertions_path, baseline_path=config.km_baseline_path, players_path=config.km_players_path)


def _load_prompts(config: AgentConfig, auth_client: AuthClient | None, *, emit=_log_message) -> dict:
    """Room prompts loaded for login. A failed read leaves the room text unsent."""
    headers = auth_client.get_auth_headers if auth_client is not None else (lambda: {})
    client = PromptClient(config.api_base_url, path=config.prompts_path, headers_provider=headers)
    try:
        documents = client.list()
        collection = PromptCollection.from_documents(documents, config.prompts_path)
    except (PromptStoreError, TypeError, ValueError) as exc:
        logger.warning("Prompts were not loaded: %s", exc)
        emit("error", f"Prompts were not loaded: {exc}")
        return {}
    return {prompt.name.lower(): prompt for prompt in collection.prompts}


