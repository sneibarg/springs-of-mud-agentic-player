import logging

from som_agentic_player.agent.AgentCollection import AgentCollection
from som_agentic_player.agent.AgentConfig import AgentConfig
from som_agentic_player.agent.AgentRegistry import AgentRegistry
from som_agentic_player.control.GameplayOutput import GameplayOutput
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.control.RuntimeOperationError import RuntimeOperationError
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
from som_agentic_player.net.telnet.HostSessionError import HostSessionBusy
from som_agentic_player.bootstrap.Bootstrapper import Bootstrapper
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.session.CheckpointStore import CheckpointStore
from som_agentic_player.session.KmPersistence import KmPersistence
from som_agentic_player.evidence.RecoveryHandoff import RecoveryHandoff
from som_agentic_player.session.RuntimePersistence import RuntimePersistence
from som_agentic_player.session.SessionBinding import SessionBinding
from som_agentic_player.channel.CommandChannel import CommandChannel
from som_agentic_player.play.CommandAvailability import restore_commands
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.channel.PlayError import PlayError
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.prompt.PromptCollection import PromptCollection

logger = logging.getLogger(__name__)


class RuntimeSession:
    """Worker-owned dependencies, gameplay callbacks, and ordered session cleanup."""

    def __init__(self, agent_name: str, config: AgentConfig, emit, *, credentials_provider=None, authenticated_context=None, host_session=None):
        self.agent_name = agent_name
        self.config = config
        self.emit = emit
        self.credentials_provider = credentials_provider
        self.authenticated_context = authenticated_context
        self.host_session = host_session
        self.registry = None
        self.agent = None
        self.player = None
        self.catalog = None
        self.output = None
        self.account = None
        self.memory = None
        self.persistence = None
        self.exporter = None
        self.control = None
        self.engine = None
        self.knowledge = None
        self._needs_full_bootstrap = False
        self._opened = False
        self._closed = False
        self._last_persistence = None
        self._last_bootstrap_report = None
        self._checkpoint_requested = getattr(config, "checkpoint_directory", None) is not None
        self._checkpoint_error = None
        self._deferred_provisions = None
        self._deferred_training = None

    def open(self) -> None:
        config = self.config
        self.registry = load_registry(config)
        self.agent = self.registry.require(self.agent_name)
        self.player = KmPlayer(_km_client(config), self.agent.account_name, self.agent.character_name)
        self.player.ensure()
        path = config.connections_path
        self.catalog = ConnectionCatalog.load(path) if path is not None and self.credentials_provider is None and self.authenticated_context is None and self.host_session is None else ConnectionCatalog([])
        self.output = GameplayOutput(console=lambda line: self.emit("gameplay", line))
        self.account = AccountSession(self.catalog, auth_base_url=config.auth_base_url, login_path=config.login_path, telnet_host=config.telnet_host, telnet_port=config.telnet_port, auth_client_factory=lambda base_url: AuthClient(base_url, login_path=config.login_path), session_factory=lambda host, port: PlayerSession(TelnetConfig(host=host, port=port), on_line=self.output.write))
        if self.authenticated_context is not None:
            self.emit("info", self.account.adopt_authenticated(self.authenticated_context, expected_account_name=self.agent.account_name))
        if self.host_session is not None:
            self.account.attach_host(self.host_session, expected_account_name=self.agent.account_name, expected_character_name=self.agent.character_name)
        self.memory = WorkingMemory()
        directory = getattr(config, "checkpoint_directory", None)
        if directory is not None:
            try:
                store = CheckpointStore(directory)
                checkpoint = store.load(self.agent)
                knowledge = None
                if checkpoint is not None:
                    self.memory, knowledge = checkpoint.restore()
                self.persistence = RuntimePersistence(store, self.agent, self.memory, knowledge=knowledge)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self._checkpoint_error = exc.__class__.__name__
                raise
        self.control = PlayerControl(memory=self.memory, output=self.output, account=self.account, knowledge_provider=lambda: self.knowledge)
        self._opened = True

    def initial_bootstrap(self) -> None:
        if not self.config.initial_bootstrap:
            return
        if self.host_session is not None:
            completed = bool(self._initial_play())
        elif self.credentials_provider is None and self.authenticated_context is None:
            completed = _run_initial_bootstrap(self.account, self.catalog, self.agent, self._initial_play, emit=self.emit)
        else:
            try:
                self.emit("info", self.connect_agent())
                if self.account.auth is not None:
                    self.emit("info", self.account.logon(self.agent.character_name))
                completed = self.account.logged_on and bool(self._initial_play())
            except RuntimeOperationError as exc:
                self.emit("error", str(exc))
                completed = False
        if not completed:
            self.emit("error", "Initial login or bootstrap did not complete; runtime remains idle.")

    def _initial_play(self):
        self.on_play()
        return self.engine

    def connect_agent(self) -> str:
        if self.host_session is not None:
            return "Host session is already attached."
        if self.credentials_provider is not None:
            return self._change_session(lambda: self.account.connect_credentials(self.agent.account_name, self.credentials_provider(self.agent.account_name), strict=True))
        if self.authenticated_context is not None:
            return self._change_session(lambda: self.account.adopt_authenticated(self.authenticated_context, expected_account_name=self.agent.account_name))
        try:
            connection = self.catalog.for_account(self.agent.account_name)
        except LookupError as exc:
            raise RuntimeOperationError("connection_not_found", str(exc), operation="connect") from None
        return self.invoke(f"connect {connection.name}")

    def _change_session(self, operation) -> str:
        self.control.handle("idle")
        self.maintain(reason="idle")
        previous = (self.account.auth, self.account.session)
        try:
            return operation()
        finally:
            if self.account.auth is not previous[0] or self.account.session is not previous[1]:
                self.memory.session.wealth.invalidate()
                self.memory.session.provisions.coins = None
                self.engine = None
                self.knowledge = None
                self.exporter = None
                if self.persistence is not None:
                    self.persistence.exporter = None

    def drive(self, on_requests, stop_requested) -> None:
        self.control.drive(self.on_play, on_bootstrap=self.on_bootstrap, on_step=self.on_step, on_maintenance=self.maintain, on_requests=on_requests, connected=lambda: not stop_requested() and (self.host_session.connected if self.host_session is not None else self.account.session is None or self.account.session.client.connected))

    def invoke(self, command: str) -> str:
        verb = command.split(maxsplit=1)[0]
        argument = command.partition(" ")[2]
        seeking_provisions = verb == "provisions" and argument in {"food", "drink"}
        seeking_training = verb == "training" and argument == "on"
        if self.host_session is not None and verb in ("connect", "logon"):
            raise RuntimeOperationError("host_managed_login", "The host owns login; attach a new HostSession for another login.", operation=verb)
        if self.host_session is not None and verb == "output":
            raise RuntimeOperationError("host_managed_transcript", "The host UI controls the normal player transcript.", operation=verb)
        if (verb in ("play", "bootstrap") or seeking_provisions or seeking_training) and not self.account.logged_on:
            raise RuntimeOperationError("not_logged_on", f"Log on with an available character before {verb}.", operation=verb)
        if (verb in ("play", "bootstrap") or seeking_provisions or seeking_training) and self.account.character is not None and (self.account.auth.account_name.lower() != self.agent.account_name.lower() or self.account.character.name.lower() != self.agent.character_name.lower()):
            raise RuntimeOperationError("identity_mismatch", "Active login does not match the enabled agent.", operation=verb)
        if seeking_provisions:
            if self.host_session is not None and self.host_session.status().owner == "manual":
                if not self.host_session.connected:
                    raise RuntimeOperationError("provision_request_failed", "The host game connection is disconnected", operation=verb, retryable=True)
                self._deferred_provisions = argument
            else:
                try:
                    SessionBinding(self.account, self.agent, self.player, self.memory).prepare()
                except (KmError, LookupError) as exc:
                    raise RuntimeOperationError("provision_request_failed", str(exc), operation=verb, retryable=True) from exc
                self._deferred_provisions = None
        elif verb == "provisions" and argument == "off":
            self._deferred_provisions = None
        if seeking_training:
            if self.host_session is not None and self.host_session.status().owner == "manual":
                if not self.host_session.connected:
                    raise RuntimeOperationError("training_request_failed", "The host game connection is disconnected", operation=verb, retryable=True)
                self._deferred_training = argument
            else:
                try:
                    SessionBinding(self.account, self.agent, self.player, self.memory).prepare()
                except (KmError, LookupError) as exc:
                    raise RuntimeOperationError("training_request_failed", str(exc), operation=verb, retryable=True) from exc
                self._deferred_training = None
        elif verb == "training" and argument == "off":
            self._deferred_training = None
        if verb == "list" and self.account.auth is None:
            raise RuntimeOperationError("not_authenticated", "Connect an account before listing characters.", operation=verb)
        if verb == "bootstrap" and self.account.logged_on:
            if argument:
                self.on_bootstrap(argument)
            else:
                self.on_bootstrap()
            if self.engine is None:
                raise PlayError("Bootstrap could not bind the active login")
            return self.control.BOOTSTRAP_REPLY
        if verb == "play" and self.account.logged_on:
            self.on_play()
            if self.engine is None:
                raise PlayError("Play could not bind the active login")
            progress = self.memory.session.bootstrap
            if progress.status == "incomplete":
                raise RuntimeOperationError("bootstrap_" + progress.status, progress.error or "Bootstrap did not complete", operation=verb, retryable=True)
        if verb == "connect":
            return self._change_session(lambda: self.account.connect(argument, strict=True))
        if verb == "logon":
            message = self._change_session(lambda: self.account.logon(argument, strict=True))
            self._load_logon_knowledge()
            return message
        if verb == "output" and argument.startswith("file"):
            path = argument.partition(" ")[2]
            try:
                if path == "off":
                    self.output.clear_session_file()
                else:
                    self.output.set_session_file(path or self.output.default_session_path)
            except (OSError, ValueError) as exc:
                raise RuntimeOperationError("output_failed", f"Session file was not written: {exc.__class__.__name__}", operation=verb, retryable=True) from None
            return self.control.handle("output")
        return self.control.handle(command)

    def _load_logon_knowledge(self) -> None:
        account = self.account
        if not account.logged_on or account.character.name.lower() != self.agent.character_name.lower() or account.auth.account_name.lower() != self.agent.account_name.lower():
            return
        try:
            binding = SessionBinding(account, self.agent, self.player, self.memory)
        except (KmError, LookupError) as exc:
            raise RuntimeOperationError("knowledge_load_failed", f"Player situation could not be loaded: {exc}", operation="logon", retryable=True) from exc
        knowledge = WorldKnowledge()
        try:
            _load_player_situation(binding, knowledge, account, self.emit)
        except RuntimeOperationError as exc:
            raise RuntimeOperationError(exc.code, str(exc), operation="logon", retryable=exc.retryable) from exc
        self.knowledge = knowledge

    def on_play(self) -> None:
        if self.engine is None or self._needs_full_bootstrap:
            self._take_host_control()
            knowledge = self.knowledge if self.knowledge is not None else self.persistence.knowledge if self.persistence is not None else None
            if self._needs_full_bootstrap:
                completed = knowledge is not None and knowledge.situation is not None and knowledge.situation.bootstrap_complete
                self.engine = _begin_play(self.account, self.registry, self.agent, self.config, self.memory, self.player, force=not completed, checkpoint_knowledge=knowledge, emit=self.emit)
                self._needs_full_bootstrap = False
            else:
                self.engine = _begin_play(self.account, self.registry, self.agent, self.config, self.memory, self.player, checkpoint_knowledge=knowledge, emit=self.emit)
            self._attach()
            self._apply_deferred_provisions()
            self._apply_deferred_training()
            self._report_bootstrap()

    def on_bootstrap(self, branch: str = ""):
        self._take_host_control()
        if branch:
            if self.engine is not None and not self.engine.observe():
                raise HostSessionBusy("The pending agent response is not fully observed")
            knowledge = self.engine.knowledge if self.engine is not None else self.knowledge if self.knowledge is not None else self.persistence.knowledge if self.persistence is not None else None
            self._needs_full_bootstrap = self._needs_full_bootstrap or self.engine is None
            self.engine = _begin_play(self.account, self.registry, self.agent, self.config, self.memory, self.player, force=True, checkpoint_knowledge=knowledge, branch=branch, emit=self.emit)
        else:
            knowledge = self.engine.knowledge if self.engine is not None else self.knowledge
            self.engine = _begin_play(self.account, self.registry, self.agent, self.config, self.memory, self.player, force=True, checkpoint_knowledge=knowledge, emit=self.emit)
            self._needs_full_bootstrap = False
        self._attach()
        self._apply_deferred_provisions()
        self._apply_deferred_training()
        self._report_bootstrap()
        return self.engine

    def _apply_deferred_provisions(self):
        if self._deferred_provisions is not None:
            self.memory.session.provisions.request(self._deferred_provisions)
            self._deferred_provisions = None
            self.memory.checkpoint()

    def _apply_deferred_training(self):
        if self._deferred_training is not None:
            self.memory.session.training.request(self._deferred_training)
            self._deferred_training = None
            self.memory.checkpoint()

    def _report_bootstrap(self) -> None:
        if self.memory is None:
            return
        progress = self.memory.session.bootstrap
        if progress.status == "not_started":
            return
        report = (progress.attempt_id, progress.status, progress.error)
        if report == self._last_bootstrap_report:
            return
        self._last_bootstrap_report = report
        if progress.status in {"incomplete", "blocked"}:
            if progress.status == "incomplete" and self.control is not None:
                self.control.handle("idle")
            self.emit("error", f"Bootstrap {progress.status}: {progress.error or 'Required evidence has not been accepted'}. Collected evidence is retained; completion has not been asserted.")
        self.emit("bootstrap_progress", "Bootstrap status updated.")

    def _take_host_control(self) -> None:
        if self.host_session is not None and not self.account.session.client.connected:
            self.account.session = self.host_session._acquire(self.account.session.token)

    def manual(self) -> str:
        if self.host_session is None:
            raise RuntimeOperationError("unsupported_operation", "Manual handoff requires a host-provided session", operation="manual")
        self.control.handle("idle")
        if self.host_session.status().owner == "manual":
            return "Manual."
        if self.engine is not None and not self.engine.observe():
            raise HostSessionBusy("The pending agent response is not fully observed")
        if self.memory.session.pending_action is not None or self.memory.session.observation_lines:
            raise HostSessionBusy("The pending agent response is not fully observed")
        self.maintain("idle")
        self.host_session._release(self.account.session.token)
        self.engine = None
        self.exporter = None
        if self.persistence is not None:
            self.persistence.exporter = None
        self.memory.session.room.depart("")
        self.memory.session.room.invalidate_presence()
        self.memory.session.clear_command_availability()
        self.memory.session.inference.active_request = None
        self.memory.session.inference.status = "superseded"
        self.memory.session.wealth.invalidate()
        self.memory.session.provisions.coins = None
        self.memory.checkpoint()
        return "Manual."

    def _attach(self) -> None:
        if self.engine is not None:
            self.knowledge = self.engine.knowledge
        if self.persistence is not None and self.engine is not None:
            self.persistence.attach(self.engine)
        elif self.engine is not None and self.engine.player is not None and self.memory.session.identity is not None:
            self.exporter = KmPersistence(self.memory, self.engine.player, validate=self.engine.handoff.guard)

    def operation_data(self, operation: str) -> dict:
        data = {}
        if operation in ("connect", "logon", "list"):
            auth = self.account.auth
            data["account_name"] = getattr(auth, "account_name", None)
            data["characters"] = [{"id": item.id, "name": item.name, "level": item.level} for item in getattr(auth, "player_character_list", [])]
            data["character_name"] = self.account.character.name if self.account.character is not None else None
        if operation in ("bootstrap", "play"):
            data["bootstrap"] = self.memory.session.bootstrap.to_review()
        if operation == "memory":
            data["review"] = self.memory.to_review()
        if operation == "output":
            data["output"] = {"enabled": self.output.enabled, "session_path": self.output.session_path}
        if operation == "explore":
            state = self.memory.session.explore
            data["explore"] = {"enabled": state.enabled, "risk": state.risk}
        if operation == "provisions":
            state = self.memory.session.provisions
            data["provisions"] = {"type": state.requested_type, "status": state.request_status, "reason": state.reason}
        if operation == "training":
            state = self.memory.session.training
            data["training"] = {"status": state.request_status, "practices": state.practices, "trains": state.trains, "practitioner_room_id": state.practitioner_room_id, "trainer_room_id": state.trainer_room_id, "reason": state.reason}
        data["persistence"] = self.persistence_review()
        return data

    def persistence_review(self) -> dict:
        saved = self.memory.session.km_save
        return {"km_export": {"status": saved.status, "saved_at": saved.saved_at, "accepted_through": saved.accepted_through}, "checkpoint": {"enabled": self._checkpoint_requested, "writes": self.persistence.write_sequence if self.persistence is not None else 0, "error": self.persistence.last_error if self.persistence is not None else self._checkpoint_error}}

    def on_step(self) -> bool:
        if self.engine is None:
            self.on_play()
            return False
        return bool(self.engine.step())

    def maintain(self, reason: str) -> None:
        try:
            if self.engine is not None:
                self.engine.maintain(reason=reason)
                self._report_bootstrap()
            elif reason == "shutdown" and self.memory.session.identity is not None and (self.host_session is None or self.host_session.status().owner == "runtime"):
                try:
                    binding = SessionBinding(self.account, self.agent, self.player, self.memory)
                    binding.prepare()
                    _handoff(self.memory, binding).tick(reason="shutdown")
                    if self.persistence is not None:
                        self.persistence.exporter = KmPersistence(self.memory, binding, validate=binding.guard)
                    else:
                        self.exporter = KmPersistence(self.memory, binding, validate=binding.guard)
                except (KmError, LookupError) as exc:
                    logger.warning("Pending bootstrap evidence was not handed off: %s", exc.__class__.__name__)
        finally:
            try:
                if self.persistence is not None:
                    self.persistence.maintain(reason=reason)
                elif self.exporter is not None:
                    self.exporter.tick(reason=reason)
            finally:
                if self.memory is not None:
                    current = self.persistence_review()
                    if current != self._last_persistence:
                        self._last_persistence = current
                        self.emit("persistence", "Persistence state updated.")

    def close(self) -> tuple[str, ...]:
        if self._closed:
            return ()
        self._closed = True
        failures = []
        if self._opened and self.host_session is not None and self.host_session.status().owner == "runtime":
            try:
                if self.engine is not None:
                    self.engine.observe()
                if self.memory.session.pending_action is not None or self.memory.session.observation_lines:
                    self.host_session._block(self.account.session.token)
            except BaseException as exc:
                self.host_session._block(self.account.session.token)
                failures.append(f"host observation: {exc.__class__.__name__}")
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


def _begin_play(account: AccountSession, registry, agent, config, memory, player: KmPlayer | None = None, force: bool = False, checkpoint_knowledge=None, *, branch: str = "", emit=_log_message) -> GameplayEngine | None:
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
    knowledge = checkpoint_knowledge if checkpoint_knowledge is not None else WorldKnowledge()
    if player is not None:
        _load_player_situation(player, knowledge, account, emit)
    completed = knowledge.situation.bootstrap_complete if knowledge.situation is not None else checkpoint_knowledge is not None
    if not force and completed and knowledge.has_commands():
        channel = CommandChannel(account.session.client, replace_existing=config.telnet_replace_existing)
        restore_commands(channel, memory, knowledge, on_prompt=player.activate if player is not None else None, validate=player.guard if player is not None else None, request_prompt=bool(memory.session.last_prompt))
        emit("info", f"Commands: {len(memory.session.available_commands.records())} verified for this session.")
        return _play_engine(account, config, memory, knowledge, player=player, room_current=False, channel=channel)

    bootstrapper = Bootstrapper(account.session, [item.character_name for item in registry.all()], character.name, memory=memory, replace_existing=config.telnet_replace_existing, prompts=_load_prompts(config, account.auth_client, emit=emit), ollama=OllamaClient(config.ollama_base_url, path=config.ollama_path), defer=config.defer_bootstrap, player=player, request_prompt=bool(memory.session.last_prompt), on_prompt=player.activate if player is not None else None, validate=player.guard if player is not None else None, on_progress=lambda: emit("bootstrap_progress", "Bootstrap progress updated."), knowledge=knowledge)
    knowledge = bootstrapper.bootstrap(branch) if branch else bootstrapper.bootstrap()
    emit("info", WorldKnowledge.summary(knowledge))
    emit("info", f"Bootstrap: {memory.session.bootstrap.status}.")
    return _play_engine(account, config, memory, knowledge, player=player, room_current=False, channel=bootstrapper.channel)


def _load_player_situation(binding, knowledge, account, emit):
    context = knowledge._situation_context
    if context is not None and context[0] is account.session and context[1] is account.auth and context[2] == binding.name:
        return
    try:
        situation = binding.read_situation()
        completed = situation.bootstrap_complete
        knowledge.apply_situation(situation)
    except (KmError, ValueError, TypeError) as exc:
        raise RuntimeOperationError("knowledge_load_failed", f"Player situation could not be loaded: {exc}", retryable=True) from exc
    knowledge._situation_context = (account.session, account.auth, binding.name)
    emit("info", f"Loaded {len(knowledge.assertions)} assertions in {len(knowledge.situation_frames)} frames from the player situation; bootstrap complete: {completed}.")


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


