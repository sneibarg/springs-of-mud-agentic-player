import threading
from collections import deque
from typing import Callable

from som_agentic_player.net.ClientLog import text as client_text
from som_agentic_player.net.rest.AuthenticatedContext import AuthenticatedContext
from som_agentic_player.net.telnet.HostPlayerSession import HostPlayerSession
from som_agentic_player.net.telnet.HostSessionError import HostSessionBusy, HostSessionError
from som_agentic_player.net.telnet.HostSessionStatus import HostSessionStatus
from som_agentic_player.net.telnet.PromptProtocol import is_prompt, reply_gate


class HostSession:
    """Push decoded lines from one host-owned, already logged-on connection.

    The sole receiver calls feed_line; host command entry uses send_manual.
    send_line and optional close callbacks must be thread-safe. A new login or
    connection requires a new adapter; disconnect is irreversible.
    """

    def __init__(self, authentication: AuthenticatedContext, character_name: str, *, telnet_host: str, telnet_port: int, send_line: Callable[[str], None], close: Callable[[], None] | None = None, close_on_stop: bool = False):
        if not isinstance(authentication, AuthenticatedContext):
            raise ValueError("authentication must be an AuthenticatedContext")
        if not isinstance(character_name, str) or not character_name.strip():
            raise ValueError("character_name must be nonempty")
        if not isinstance(telnet_host, str) or not telnet_host.strip():
            raise ValueError("telnet_host must be nonempty")
        if type(telnet_port) is not int or not 1 <= telnet_port <= 65535:
            raise ValueError("telnet_port must be a TCP port")
        if not callable(send_line) or (close is not None and not callable(close)):
            raise ValueError("Host transport callbacks must be callable")
        if not isinstance(close_on_stop, bool) or (close_on_stop and close is None):
            raise ValueError("close_on_stop requires a close callback and a boolean policy")
        self._authentication = AuthenticatedContext(authentication.auth_base_url, authentication.snapshot(), authentication.jwt_token)
        character = self._authentication.auth.character_named(character_name)
        self._character_name, self._character_id = character.name, character.id
        self._telnet_host, self._telnet_port = telnet_host.strip(), telnet_port
        self._send_callback, self._close_callback = send_line, close
        self._close_on_stop = close_on_stop
        self._lock = threading.Lock()
        self._writes = threading.Lock()
        self._connected = True
        self._owner = "manual"
        self._token = None
        self._epoch = 0
        self._input = deque()
        self._last_prompt = ""
        self._prompt_number = 0
        self._uncertain_at = None
        self._pending = False
        self._frame_open = False
        self._gate = ""

    @property
    def authentication(self) -> AuthenticatedContext:
        return AuthenticatedContext(self._authentication.auth_base_url, self._authentication.snapshot(), self._authentication.jwt_token)

    @property
    def character_name(self) -> str:
        return self._character_name

    @property
    def character_id(self) -> str:
        return self._character_id

    @property
    def telnet_host(self) -> str:
        return self._telnet_host

    @property
    def telnet_port(self) -> int:
        return self._telnet_port

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._connected

    def status(self) -> HostSessionStatus:
        with self._lock:
            return HostSessionStatus(self._connected, self._owner, self._token is not None, bool(self._last_prompt) and not self._pending and not self._frame_open, len(self._input))

    def feed_line(self, line: str) -> None:
        if not isinstance(line, str) or "\n" in line or "\r" in line:
            raise ValueError("feed_line requires one decoded line without line endings")
        with self._lock:
            if not self._connected:
                raise HostSessionError("Disconnected host session cannot accept another stream")
            client_text("recv", line)
            if is_prompt(line):
                self._last_prompt = line.strip()
                self._prompt_number += 1
                self._pending = False
                self._frame_open = False
                self._gate = ""
            else:
                self._frame_open = True
                self._gate = reply_gate(line) or self._gate
            if self._owner in ("runtime", "blocked"):
                self._input.append(line)

    def send_manual(self, line: str) -> None:
        self._send(line)

    def disconnected(self) -> None:
        with self._lock:
            self._connected = False
            self._owner = "disconnected"
            self._epoch += 1

    def recover_manual(self) -> None:
        """Explicitly acknowledge a late completed reply after a failed runtime detached."""
        with self._writes, self._lock:
            if not self._connected or self._token is not None or self._owner != "blocked":
                raise HostSessionBusy("Manual recovery requires a connected, detached blocked session")
            if self._pending or self._frame_open or not self._last_prompt or (self._uncertain_at is not None and self._prompt_number <= self._uncertain_at):
                raise HostSessionBusy("Wait for a fresh playing prompt before manual recovery")
            self._input.clear()
            self._uncertain_at = None
            self._owner = "manual"
            self._epoch += 1

    def _attach(self) -> HostPlayerSession:
        with self._writes, self._lock:
            if not self._connected:
                raise HostSessionError("Host session is disconnected")
            if self._token is not None or self._owner != "manual":
                raise HostSessionBusy("Host session is already attached or awaiting recovery")
            self._token = object()
            return HostPlayerSession(self, self._token, self._epoch)

    def _acquire(self, token) -> HostPlayerSession:
        with self._writes, self._lock:
            self._require_attachment(token)
            if self._owner == "runtime":
                return HostPlayerSession(self, token, self._epoch)
            if self._owner != "manual" or self._pending or self._frame_open or not self._last_prompt or self._uncertain_at is not None:
                raise HostSessionBusy("Wait for the manual exchange's playing prompt before taking control")
            self._epoch += 1
            self._owner = "runtime"
            self._input.clear()
            self._input.append(self._last_prompt)
            return HostPlayerSession(self, token, self._epoch)

    def _release(self, token) -> None:
        with self._writes, self._lock:
            self._require_attachment(token)
            if self._owner == "manual":
                return
            if self._owner != "runtime" or self._pending or self._frame_open or self._input or not self._last_prompt or self._uncertain_at is not None:
                raise HostSessionBusy("The agent exchange is not fully observed at a playing prompt")
            self._owner = "manual"
            self._epoch += 1

    def _detach(self, token) -> None:
        close = None
        with self._writes:
            with self._lock:
                if self._token is not token:
                    return
                self._token = None
                self._epoch += 1
                if self._connected and self._owner == "runtime":
                    self._owner = "manual" if not self._pending and not self._frame_open and not self._input and self._uncertain_at is None else "blocked"
                if self._close_on_stop:
                    self._connected = False
                    self._owner = "disconnected"
                    close = self._close_callback
        if close is not None:
            close()

    def _authorized(self, token, epoch: int) -> bool:
        with self._lock:
            return self._connected and self._owner == "runtime" and self._token is token and self._epoch == epoch

    def _block(self, token) -> None:
        with self._writes, self._lock:
            if self._token is token and self._connected:
                self._owner = "blocked"
                self._epoch += 1

    def _require_attachment(self, token) -> None:
        if not self._connected or self._token is not token:
            raise HostSessionError("Host connection identity changed or disconnected")

    def _poll(self, token, epoch: int) -> str | None:
        with self._lock:
            self._require_attachment(token)
            if self._owner != "runtime" or self._epoch != epoch:
                raise HostSessionError("Host command lease is no longer current")
            return self._input.popleft() if self._input else None

    def _send(self, line: str, *, token=None, epoch=None) -> None:
        if not isinstance(line, str) or "\n" in line or "\r" in line:
            raise ValueError("Commands must be single lines")
        with self._writes:
            with self._lock:
                if not self._connected:
                    raise HostSessionError("Host session is disconnected")
                expected = "manual" if token is None else "runtime"
                if self._owner != expected or (token is not None and (self._token is not token or self._epoch != epoch)):
                    raise HostSessionBusy("Another controller owns this session")
                continuation = (self._gate == "pager" and line == "") or (self._gate == "replace" and line.upper() in ("Y", "N"))
                if self._uncertain_at is not None or ((self._pending or not self._last_prompt) and not continuation):
                    raise HostSessionBusy("Wait for the current exchange's playing prompt")
                self._pending = True
                self._gate = ""
            client_text("send", line)
            try:
                self._send_callback(line)
            except BaseException:
                with self._lock:
                    self._uncertain_at = self._prompt_number
                    if self._connected:
                        self._owner = "blocked"
                raise HostSessionError("Host command send failed; its outcome is uncertain") from None
