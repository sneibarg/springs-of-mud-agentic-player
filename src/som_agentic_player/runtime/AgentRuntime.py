import logging
import threading
from collections import deque
from concurrent.futures import CancelledError, Future
from copy import deepcopy
from dataclasses import asdict
from queue import Empty, Full, Queue
from typing import Callable

from som_agentic_player.agent.AgentConfig import AgentConfig
from som_agentic_player.cli.ControlProtocol import UNKNOWN_COMMAND, accepted_command
from som_agentic_player.control.RuntimeOperationError import RuntimeOperationError
from som_agentic_player.runtime.RuntimeOperationFuture import RuntimeOperationFuture
from som_agentic_player.runtime.RuntimeOperationResult import RuntimeOperationResult
from som_agentic_player.control.GameplayOutput import is_authentication_detail
from som_agentic_player.net.rest.AuthenticatedContext import AuthenticatedContext
from som_agentic_player.net.telnet.HostSession import HostSession
from som_agentic_player.net.telnet.HostSessionError import HostSessionBusy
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

    def __init__(self, agent_name: str, config: AgentConfig, *, credentials_provider: Callable[[str], str] | None = None, authenticated_context: AuthenticatedContext | None = None, host_session: HostSession | None = None):
        if not isinstance(agent_name, str) or not agent_name.strip():
            raise ValueError("agent_name must be nonempty")
        if credentials_provider is not None and not callable(credentials_provider):
            raise ValueError("credentials_provider must be callable")
        if authenticated_context is not None and not isinstance(authenticated_context, AuthenticatedContext):
            raise ValueError("authenticated_context must be an AuthenticatedContext")
        if credentials_provider is not None and authenticated_context is not None:
            raise ValueError("Choose credentials_provider or authenticated_context")
        if host_session is not None and not isinstance(host_session, HostSession):
            raise ValueError("host_session must be a HostSession")
        if host_session is not None and (credentials_provider is not None or authenticated_context is not None):
            raise ValueError("HostSession supplies its own authentication")
        self.agent_name = agent_name.strip()
        self.config = config
        self._credentials_provider = credentials_provider
        self._authenticated_context = authenticated_context
        self._host_session = host_session
        self._command_owner = "manual" if host_session is not None else "runtime"
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ready = Future()
        self._requests = Queue(maxsize=128)
        self._events = deque(maxlen=1024)
        self._sequence = 0
        self._next_request_id = 0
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

    def connect(self, connection_name: str | None = None) -> RuntimeOperationFuture:
        return self._submit("_connect_agent") if connection_name is None else self.submit(f"connect {connection_name}")

    def logon(self, character_name: str) -> RuntimeOperationFuture:
        return self.submit(f"logon {character_name}")

    def play(self) -> RuntimeOperationFuture:
        return self.submit("play")

    def idle(self) -> RuntimeOperationFuture:
        return self.submit("idle")

    def bootstrap(self, branch: str = "") -> RuntimeOperationFuture:
        return self.submit("bootstrap" + (" " + branch if branch else ""))

    def provisions(self, kind: str = "") -> RuntimeOperationFuture:
        return self.submit("provisions" + (" " + kind if kind else ""))

    def training(self, verb: str = "") -> RuntimeOperationFuture:
        return self.submit("training" + (" " + verb if verb else ""))

    def manual(self) -> RuntimeOperationFuture:
        return self._submit("_manual")

    def submit(self, command: str) -> RuntimeOperationFuture:
        parsed = accepted_command(command) if isinstance(command, str) else None
        if parsed is None:
            return self._submit("_invalid", rejection=("invalid_command", UNKNOWN_COMMAND, False))
        return self._submit(parsed)

    def memory_review(self) -> RuntimeOperationFuture:
        """Resolve to a detached review; terminal reviews remain available after shutdown."""
        with self._lock:
            review = self._final_review
            if review is not None:
                future = self._new_operation(None)
                future._accept()
                self._append_event("operation_accepted", "Operation accepted.", future=future)
        if review is not None:
            self._emit("operation_started", "Memory review started.", future=future)
            snapshot = deepcopy(review)
            self._emit("operation_completed", "Memory review completed.", future=future)
            future.set_result(snapshot)
            return future
        return self._submit(None)

    def _new_operation(self, command) -> RuntimeOperationFuture:
        self._next_request_id += 1
        operation = {None: "memory_review", "_connect_agent": "connect", "_manual": "manual", "_invalid": "invalid"}.get(command)
        return RuntimeOperationFuture(self._next_request_id, operation or command.split(maxsplit=1)[0])

    def _submit(self, command, *, rejection=None) -> RuntimeOperationFuture:
        with self._lock:
            future = self._new_operation(command)
            if rejection is None and (self._state not in ("starting", "running") or self._stop.is_set()):
                rejection = ("runtime_unavailable", "Agent runtime is not accepting requests", False)
            if rejection is None:
                try:
                    self._requests.put_nowait((command, future))
                    future._accept()
                    self._append_event("operation_accepted", "Operation accepted.", future=future)
                    return future
                except Full:
                    rejection = ("queue_full", "Agent runtime request queue is full", True)
            code, message, retryable = rejection
            error = RuntimeOperationError(code, message, operation=future.operation, request_id=future.request_id, retryable=retryable)
            self._append_event("operation_rejected", message, future=future, code=code, data={"retryable": retryable})
        future.set_exception(error)
        return future

    def status(self) -> RuntimeStatus:
        with self._lock:
            return RuntimeStatus(self.agent_name, self._state, self._mode, self._logged_on, self._error, self._dropped_events, self._command_owner)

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

    def _append_event(self, kind: str, message: str, *, future=None, code=None, data=None) -> None:
        self._sequence += 1
        if len(self._events) == self._events.maxlen:
            self._dropped_events += 1
        self._events.append(RuntimeEvent(self._sequence, kind, message, future.request_id if future is not None else None, future.operation if future is not None else None, code, data or {}))

    def _emit(self, kind: str, message: str, *, future=None, code=None, data=None) -> None:
        if is_authentication_detail(message):
            if future is None:
                return
            message = "Operation state changed."
        if data is None and self._session is not None:
            if kind == "bootstrap_progress" and self._session.memory is not None:
                progress = self._session.memory.session.bootstrap
                data = {"bootstrap": {"attempt_id": progress.attempt_id, "status": progress.status, "stages": dict(progress.stages), "required_count": len(progress.required_ids)}}
            elif kind == "persistence":
                data = self._session.persistence_review()
        with self._lock:
            self._append_event(kind, message, future=future, code=code, data=data)

    def _capture_status(self) -> None:
        session = self._session
        mode = session.control.mode if session.control is not None else "idle"
        logged_on = bool(session.account is not None and session.account.logged_on)
        if self._host_session is not None:
            logged_on = logged_on and self._host_session.connected
        owner = self._host_session.status().owner if self._host_session is not None else "runtime"
        with self._lock:
            changed = (self._mode, self._logged_on, self._command_owner) != (mode, logged_on, owner)
            self._mode, self._logged_on = mode, logged_on
            self._command_owner = owner
        if changed:
            self._emit("status", f"Mode {mode}; logged on: {logged_on}; command owner: {owner}.", data=asdict(self.status()))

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
                self._emit("operation_cancelled", "Operation cancelled before execution.", future=future, code="cancelled")
                continue
            self._emit("operation_started", "Operation started.", future=future)
            try:
                if command is None:
                    result = deepcopy(self._session.memory.to_review())
                else:
                    if command == "_connect_agent":
                        message = self._session.connect_agent()
                    elif command == "_manual":
                        message = self._session.manual()
                    else:
                        message = self._session.invoke(command)
                    self._capture_status()
                    data = self._session.operation_data(future.operation)
                    data["status"] = asdict(self.status())
                    result = RuntimeOperationResult(future.request_id, future.operation, message, data)
                bootstrapped = bootstrapped or command is not None and command.split(maxsplit=1)[0] == "bootstrap"
                self._capture_status()
            except (RuntimeOperationError, HostSessionBusy) as exc:
                code = exc.code if isinstance(exc, RuntimeOperationError) else "session_busy"
                error = RuntimeOperationError(code, str(exc), operation=future.operation, request_id=future.request_id, retryable=exc.retryable if isinstance(exc, RuntimeOperationError) else True)
                self._capture_status()
                self._emit("operation_failed", str(error), future=future, code=code, data={"retryable": error.retryable})
                future.set_exception(error)
                continue
            except BaseException as exc:
                error = RuntimeOperationError("execution_failed", f"Operation failed ({exc.__class__.__name__}).", operation=future.operation, request_id=future.request_id)
                self._emit("operation_failed", str(error), future=future, code=error.code, data={"error_type": exc.__class__.__name__, "retryable": False})
                future.set_exception(error)
                raise
            self._emit("operation_completed", "Operation completed.", future=future, data={"status": asdict(self.status())})
            future.set_result(result)
        return bootstrapped

    def _run(self) -> None:
        failure = None
        cleanup_errors = ()
        try:
            if self._stop.is_set():
                self._ready.set_exception(CancelledError("Agent runtime stopped during startup"))
                return
            self._session = RuntimeSession(self.agent_name, self.config, self._emit, credentials_provider=self._credentials_provider, authenticated_context=self._authenticated_context, host_session=self._host_session)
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
                persistence = self._session.persistence_review() if self._session is not None and self._session.memory is not None else {}
                self._result = RuntimeResult(int(failure is not None or bool(cleanup_errors)), self._error, cleanup_errors, persistence)
                self._state = "failed" if self._result.exit_code else "stopped"
            self._emit("stopped", "Agent runtime stopped.")

    def _reject_pending(self) -> None:
        while True:
            try:
                _command, future = self._requests.get_nowait()
            except Empty:
                return
            if future.set_running_or_notify_cancel():
                self._emit("operation_failed", "Agent runtime stopped before the request ran", future=future, code="runtime_stopped")
                future.set_exception(RuntimeOperationError("runtime_stopped", "Agent runtime stopped before the request ran", operation=future.operation, request_id=future.request_id))
            else:
                self._emit("operation_cancelled", "Operation cancelled before execution.", future=future, code="cancelled")
