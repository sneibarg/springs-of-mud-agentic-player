import json
import logging
import threading

from typing import Callable, Optional

from som_agentic_player.cli.ControlProtocol import BOOTSTRAP_USAGE, PROVISIONS_USAGE, TRAINING_USAGE, UNKNOWN_COMMAND, WK_USAGE, accepted_command
from som_agentic_player.control.WorldKnowledgeControl import WorldKnowledgeControl
from som_agentic_player.control.GameplayOutput import GameplayOutput
from som_agentic_player.control.EvidenceReviewControl import EvidenceReviewControl
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.AccountSession import AccountSession


logger = logging.getLogger(__name__)


class PlayerControl:
    """Operator commands for one agent process.

    `handle` accepts `idle`, `play`, `explore`, `provisions`, `training`, `bootstrap`, `memory`, `wk`, `output`,
    `connect`, `list`, and `logon`. `explore` starts off. `explore on` enables
    cautious exploration, `explore steady` uses one room scan, `explore bold`
    walks without scanning, and none of them changes idle or play. The production caller
    is the localhost control socket.
    `start` reads the same commands from an injected reader. The mode changes
    for `idle` and `play`. `drive` runs on the caller thread. It invokes
    `on_play` once, the first time the mode is play, then `on_step` while the
    mode stays play. `idle` stops the steps and leaves the session connected.
    A later `play` steps again and does not call `on_play` again. `bootstrap`
    asks that same thread to bootstrap again, and that iteration does not
    step. `connect` logs in a saved account.
    `logon` accepts only a character from that account. `memory`, `wk`, `output`,
    `provisions`, `training`, and `bootstrap` do not change the mode.
    """

    IDLE = "idle"
    PLAY = "play"
    EXPLORE = "explore"
    BOOTSTRAP = "bootstrap"
    MEMORY = "memory"
    OUTPUT = "output"
    CONNECT = "connect"
    LIST = "list"
    LOGON = "logon"
    GREETING = f"Idle. Commands: idle, play, explore, {PROVISIONS_USAGE}, {TRAINING_USAGE}, {BOOTSTRAP_USAGE}, memory, {WK_USAGE}, evidence review [id|offset], evidence discard <id|all>, output, connect, list, logon."
    EXPLORE_OFF = "Explore off."
    EXPLORE_ON = "Explore on. Risk cautious."
    IDLE_REPLY = "Idle."
    PLAY_REPLY = "Play."
    BOOTSTRAP_REPLY = "Bootstrap."
    UNKNOWN_REPLY = UNKNOWN_COMMAND

    def __init__(self, reader: Optional[Callable[[], str]] = None, writer: Optional[Callable[[str], None]] = None, memory: Optional[WorkingMemory] = None, output: Optional[GameplayOutput] = None, account: Optional[AccountSession] = None, knowledge_provider: Optional[Callable[[], object]] = None):
        self._reader = reader or _default_reader
        self._writer = writer or _default_writer
        self.memory = memory if memory is not None else WorkingMemory()
        self.output = output if output is not None else GameplayOutput()
        self.account = account
        self._knowledge_provider = knowledge_provider or (lambda: None)
        self._mode = self.IDLE
        self._condition = threading.Condition()
        self._stop = threading.Event()
        self._bootstrap_requested = None
        self._thread: Optional[threading.Thread] = None

    @property
    def mode(self) -> str:
        with self._condition:
            return self._mode

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    @property
    def thread(self) -> Optional[threading.Thread]:
        return self._thread

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._write(self.GREETING)
        self._thread = threading.Thread(target=self._listen, name="PlayerControl", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._condition:
            self._condition.notify_all()

    def join(self, timeout: Optional[float] = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def drive(self, on_play: Callable[[], None], *, on_bootstrap: Optional[Callable[..., None]] = None, on_step: Optional[Callable[[], object]] = None, on_maintenance: Optional[Callable[[str], None]] = None, on_requests: Optional[Callable[[], object]] = None, connected: Callable[[], bool] = lambda: True, wait_s: float = 0.2) -> None:
        """Run play and bounded maintenance on the caller thread, including while idle."""
        played = False
        previous_mode = self.mode
        while True:
            if on_requests is not None and on_requests():
                continue
            with self._condition:
                if self._stop.is_set() or not connected():
                    return
                mode = self._mode
                requested = self._bootstrap_requested
                should_play = mode == self.PLAY and not played
                should_step = mode == self.PLAY and played and on_step is not None
                if requested is not None:
                    self._bootstrap_requested = None
            reason = "idle" if previous_mode == self.PLAY and mode == self.IDLE else "periodic"
            previous_mode = mode
            if requested is not None:
                if on_bootstrap is not None:
                    if requested:
                        on_bootstrap(requested)
                    else:
                        on_bootstrap()
                continue
            if should_play:
                on_play()
                played = True
                continue
            acted = bool(on_step()) if should_step else False
            if on_maintenance is not None:
                on_maintenance(reason)
            if not acted:
                with self._condition:
                    if not self._stop.is_set():
                        self._condition.wait(wait_s)

    def _listen(self) -> None:
        try:
            while not self._stop.is_set():
                line = self._read_line()
                if line is None or self._stop.is_set():
                    break
                reply = self.handle(line)
                if reply:
                    self._write(reply)
        finally:
            self.stop()

    def _read_line(self) -> Optional[str]:
        try:
            line = self._reader()
        except EOFError:
            return None
        return line if isinstance(line, str) else None

    def handle(self, line: str) -> str:
        """Run one known command. Any other shape is rejected before dispatch."""
        command = accepted_command(line)
        if command is None:
            logger.info("Unknown control command.")
            return self.UNKNOWN_REPLY
        return self._dispatch(command)

    def _dispatch(self, line: str) -> str:
        parts = line.split(maxsplit=1)
        command = parts[0]
        argument = parts[1] if len(parts) > 1 else ""
        if command == self.EXPLORE:
            return self._set_explore(argument)
        if command == "provisions":
            return self._provisions(argument)
        if command == "training":
            return self._training(argument)
        if command == self.BOOTSTRAP:
            return self._request_bootstrap(argument)
        if command == self.MEMORY:
            return self._dump_memory(argument)
        if command == "wk":
            return WorldKnowledgeControl(self._knowledge_provider()).handle(argument)
        if command == "evidence":
            return EvidenceReviewControl(self.memory).handle(argument)
        if command == self.OUTPUT:
            return self._output(argument)
        if command == self.CONNECT:
            return self._connect(argument)
        if command == self.LIST:
            return self._list_characters()
        if command == self.LOGON:
            return self._logon(argument)
        with self._condition:
            if command == self.IDLE:
                self._mode = self.IDLE
                self._condition.notify_all()
                logger.info("Control mode is idle.")
                return self.IDLE_REPLY
            if command == self.PLAY:
                if self.account is not None and not self.account.logged_on:
                    return "Log on with an available character before play."
                self._mode = self.PLAY
                self._condition.notify_all()
                logger.info("Control mode is play.")
                return self.PLAY_REPLY
        logger.info("Unknown control command.")
        return self.UNKNOWN_REPLY

    def _set_explore(self, argument: str) -> str:
        state = self.memory.session.explore
        verb = argument.strip().lower()
        if not verb:
            return self._explore_status()
        if verb == "off":
            state.disable()
            logger.info("Explore is off.")
            return self._explore_status()
        if verb == "on":
            verb = "cautious"
        if verb in {"cautious", "steady", "bold"}:
            state.enable(verb)
            logger.info("Explore is on. Risk is %s.", state.risk)
            return self._explore_status()
        logger.info("Unknown control command.")
        return self.UNKNOWN_REPLY

    def _explore_status(self) -> str:
        state = self.memory.session.explore
        if not state.enabled:
            return self.EXPLORE_OFF
        return f"Explore on. Risk {state.risk}."

    def _provisions(self, argument: str) -> str:
        state = self.memory.session.provisions
        if argument:
            if argument != "off" and self.account is not None and not self.account.logged_on:
                return "Log on with an available character before provisions."
            state.request(argument)
            self.memory.checkpoint()
        if state.request_status == "idle":
            return "Provision search off."
        result = f"Provisions {state.requested_type}: {state.request_status}."
        return result + (" " + state.reason if state.reason else "")

    def _training(self, argument: str) -> str:
        state = self.memory.session.training
        if argument:
            if argument != "off" and self.account is not None and not self.account.logged_on:
                return "Log on with an available character before training."
            state.request(argument)
            self.memory.checkpoint()
        if state.request_status == "idle":
            return "Training off."
        result = f"Training {state.request_status}."
        if state.practices is not None and state.trains is not None:
            result += f" {state.practices} practices, {state.trains} trains."
        found = [name for name, room_id in (("practitioner", state.practitioner_room_id), ("trainer", state.trainer_room_id)) if room_id]
        if found:
            result += " Found " + " and ".join(found) + "."
        return result + (" " + state.reason if state.reason else "")

    def _request_bootstrap(self, branch: str = "") -> str:
        if self.account is not None and not self.account.logged_on:
            return "Log on with an available character before bootstrap."
        with self._condition:
            self._bootstrap_requested = branch
            self._condition.notify_all()
        logger.info("Bootstrap requested: %s.", branch or "all")
        return self.BOOTSTRAP_REPLY

    def _dump_memory(self, argument: str) -> str:
        if argument.strip():
            return "Memory file persistence has been removed; use memory without a path."
        return json.dumps(self.memory.to_review(), indent=2, ensure_ascii=False)

    def _connect(self, argument: str) -> str:
        if self.account is None:
            return "No saved connections are available."
        return self.account.connect(argument)

    def _list_characters(self) -> str:
        if self.account is None:
            return "Connect an account before listing characters."
        return self.account.list_characters()

    def _logon(self, argument: str) -> str:
        if self.account is None:
            return "Connect an account before logon."
        return self.account.logon(argument)

    def _output(self, argument: str) -> str:
        parts = argument.split(maxsplit=1)
        if not parts:
            return self._output_status()
        verb = parts[0].lower()
        rest = parts[1] if len(parts) > 1 else ""
        if verb == "on":
            self.output.enable()
            return self._output_status()
        if verb == "off":
            self.output.disable()
            return self._output_status()
        if verb == "file":
            if rest.lower() == "off":
                self.output.clear_session_file()
                return self._output_status()
            return self._set_session_file(rest or self.output.default_session_path)
        logger.info("Unknown control command.")
        return self.UNKNOWN_REPLY

    def _set_session_file(self, path: str) -> str:
        try:
            self.output.set_session_file(path)
        except (OSError, ValueError) as exc:
            logger.warning("Session file was not opened: %s", exc.__class__.__name__)
            return f"Session file was not written: {exc.__class__.__name__}"
        return self._output_status()

    def _output_status(self) -> str:
        state = "Output on." if self.output.enabled else "Output off."
        path = self.output.session_path
        if path:
            return f"{state} Session file {path}."
        return state

    def _write(self, text: str) -> None:
        self._writer(text)


def _default_reader() -> str:
    return input()


def _default_writer(text: str) -> None:
    print(text, flush=True)
