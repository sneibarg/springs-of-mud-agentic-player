import logging
import threading
from collections import deque
from concurrent.futures import CancelledError, Future
from copy import deepcopy
from queue import Empty, Full, Queue

from som_agentic_player.agent.AgentConfig import AgentConfig
from som_agentic_player.cli.ControlProtocol import UNKNOWN_COMMAND, accepted_command
from som_agentic_player.control.GameplayOutput import is_authentication_detail
from som_agentic_player.runtime.RuntimeEvent import RuntimeEvent
from som_agentic_player.runtime.RuntimeResult import RuntimeResult
from som_agentic_player.runtime.RuntimeSession import RuntimeSession
from som_agentic_player.runtime.RuntimeStatus import RuntimeStatus


logger = logging.getLogger(__name__)


class AgentRuntime:
    """One single-use agent worker. Construction performs no I/O or thread startup.

    start() resolves after startup and optional initial bootstrap. Requests execute
    between gameplay exchanges. Future callbacks run on the completing thread;
    hosts should poll events or marshal callbacks onto their own UI thread.
    """

    def __init__(self, agent_name: str, config: AgentConfig):
        if not isinstance(agent_name, str) or not agent_name.strip():
            raise ValueError("agent_name must be nonempty")
        self.agent_name = agent_name.strip()
        self.config = config
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ready = Future()
        self._requests = Queue(maxsize=128)
        self._events = deque(maxlen=1024)
        self._sequence = 0
        self._dropped_events = 0
        self._state = "created"
        self._mode = "idle"
        self._logged_on = False
        self._error = None
        self._result = None
        self._thread = None
        self._session = None
        self._final_review = None

    def start(self) -> Future[None]:
        with self._lock:
            if self._state in ("starting", "running"):
                return self._ready
            if self._state != "created":
                raise RuntimeError("AgentRuntime is single-use; create a new runtime to restart")
            self._state = "starting"
            self._ready.set_running_or_notify_cancel()
            self._thread = threading.Thread(target=self._run, name=f"AgentRuntime:{self.agent_name}")
        try:
            self._thread.start()
        except Exception as exc:
            self._stop.set()
            with self._lock:
                self._state = "failed"
                self._error = f"Worker startup failed ({exc.__class__.__name__})."
                self._result = RuntimeResult(1, self._error)
            self._ready.set_exception(exc)
            self._reject_pending()
        return self._ready

    def connect(self, connection_name: str) -> Future[str]:
        return self.submit(f"connect {connection_name}")

    def logon(self, character_name: str) -> Future[str]:
        return self.submit(f"logon {character_name}")

    def play(self) -> Future[str]:
        return self.submit("play")

    def idle(self) -> Future[str]:
        return self.submit("idle")

    def bootstrap(self) -> Future[str]:
        return self.submit("bootstrap")

    def submit(self, command: str) -> Future[str]:
        parsed = accepted_command(command) if isinstance(command, str) else None
        if parsed is None:
            future = Future()
            future.set_exception(ValueError(UNKNOWN_COMMAND))
            return future
        return self._submit(parsed)

    def memory_review(self) -> Future[dict]:
        """Resolve to a detached memory review collected at a worker boundary."""
        with self._lock:
            review = self._final_review
        if review is not None:
            future = Future()
            future.set_result(deepcopy(review))
            return future
        return self._submit(None)

    def _submit(self, command) -> Future:
        future = Future()
        with self._lock:
            if self._state not in ("starting", "running") or self._stop.is_set():
                error = RuntimeError("Agent runtime is not accepting requests")
            else:
                try:
                    self._requests.put_nowait((command, future))
                    return future
                except Full:
                    error = RuntimeError("Agent runtime request queue is full")
        future.set_exception(error)
        return future

    def status(self) -> RuntimeStatus:
        with self._lock:
            return RuntimeStatus(self.agent_name, self._state, self._mode, self._logged_on, self._error, self._dropped_events)

    def poll_events(self, max_events: int = 100) -> list[RuntimeEvent]:
        if isinstance(max_events, bool) or not isinstance(max_events, int) or max_events < 1:
            raise ValueError("max_events must be a positive integer")
        with self._lock:
            return [self._events.popleft() for _ in range(min(max_events, len(self._events)))]

    def request_stop(self) -> None:
        self._stop.set()
        cancel_ready = False
        with self._lock:
            if self._state == "created":
                self._state = "stopped"
                self._result = RuntimeResult(0)
                cancel_ready = True
            elif self._state in ("starting", "running"):
                self._state = "stopping"
        if cancel_ready:
            self._ready.cancel()

    def join(self, timeout: float | None = None) -> RuntimeResult | None:
        with self._lock:
            thread = self._thread
        if thread is not None:
            if thread is threading.current_thread():
                raise RuntimeError("The runtime worker cannot join itself")
            if thread.ident is not None:
                thread.join(timeout)
            if thread.is_alive():
                return None
        with self._lock:
            return self._result

    def _emit(self, kind: str, message: str) -> None:
        if is_authentication_detail(message):
            return
        with self._lock:
            self._sequence += 1
            if len(self._events) == self._events.maxlen:
                self._dropped_events += 1
            self._events.append(RuntimeEvent(self._sequence, kind, message))

    def _capture_status(self) -> None:
        session = self._session
        mode = session.control.mode if session.control is not None else "idle"
        logged_on = bool(session.account is not None and session.account.logged_on)
        with self._lock:
            changed = (self._mode, self._logged_on) != (mode, logged_on)
            self._mode, self._logged_on = mode, logged_on
        if changed:
            self._emit("status", f"Mode {mode}; logged on: {logged_on}.")

    def _drain_requests(self) -> bool:
        self._capture_status()
        bootstrapped = False
        for _ in range(16):
            if self._stop.is_set():
                return bootstrapped
            try:
                command, future = self._requests.get_nowait()
            except Empty:
                return bootstrapped
            if not future.set_running_or_notify_cancel():
                continue
            try:
                result = deepcopy(self._session.memory.to_review()) if command is None else self._session.invoke(command)
                bootstrapped = bootstrapped or command == "bootstrap"
                self._capture_status()
            except BaseException as exc:
                future.set_exception(exc)
                raise
            future.set_result(result)
        return bootstrapped

    def _run(self) -> None:
        failure = None
        cleanup_errors = ()
        try:
            if self._stop.is_set():
                self._ready.set_exception(CancelledError("Agent runtime stopped during startup"))
                return
            self._session = RuntimeSession(self.agent_name, self.config, self._emit)
            self._session.open()
            if not self._stop.is_set():
                self._session.initial_bootstrap()
            self._capture_status()
            with self._lock:
                if not self._stop.is_set():
                    self._state = "running"
            if self._stop.is_set():
                self._ready.set_exception(CancelledError("Agent runtime stopped during startup"))
            else:
                self._ready.set_result(None)
                self._emit("ready", "Agent runtime is ready.")
                self._session.drive(self._drain_requests, self._stop.is_set)
        except KeyboardInterrupt:
            if not self._ready.done():
                self._ready.set_exception(CancelledError("Agent runtime stopped during startup"))
        except BaseException as exc:
            failure = exc
            if not self._ready.done():
                self._ready.set_exception(exc)
            self._emit("error", f"Agent runtime failed ({exc.__class__.__name__}).")
            logger.error("Agent runtime failed: %s", exc.__class__.__name__)
        finally:
            self._stop.set()
            with self._lock:
                self._state = "stopping"
            self._reject_pending()
            if self._session is not None:
                try:
                    cleanup_errors = self._session.close()
                    self._capture_status()
                except BaseException as exc:
                    cleanup_errors = (*cleanup_errors, f"session cleanup: {exc.__class__.__name__}")
                    self._emit("error", cleanup_errors[-1])
                if self._session.memory is not None:
                    try:
                        review = deepcopy(self._session.memory.to_review())
                        with self._lock:
                            self._final_review = review
                    except BaseException as exc:
                        cleanup_errors = (*cleanup_errors, f"final memory review: {exc.__class__.__name__}")
            with self._lock:
                self._error = failure.__class__.__name__ if failure is not None else ("Shutdown cleanup failed" if cleanup_errors else None)
                self._result = RuntimeResult(int(failure is not None or bool(cleanup_errors)), self._error, cleanup_errors)
                self._state = "failed" if self._result.exit_code else "stopped"
            self._emit("stopped", "Agent runtime stopped.")

    def _reject_pending(self) -> None:
        while True:
            try:
                _command, future = self._requests.get_nowait()
            except Empty:
                return
            if future.set_running_or_notify_cancel():
                future.set_exception(RuntimeError("Agent runtime stopped before the request ran"))
