import logging
import time
from dataclasses import dataclass

from typing import Callable, Optional

from som_agentic_player.net.telnet.PromptProtocol import is_prompt
from som_agentic_player.channel.PlayError import AuthenticationRejected, CharacterSavePending, PlayError, PromptTimeout, SessionDeclined


logger = logging.getLogger(__name__)

_PAGER = "[hit enter to continue]"
_REPLACE = "do you wish to connect anyway"
_REPLACE_AGAIN = "please type y or n"
_SAVING = "that character is being saved"
_REJECTED = ("authentication failed", "invalid authentication message", "your site has been banned from this mud")


def _server_text(line: str) -> str:
    text = line.strip()
    if text.lower().startswith("error:"):
        text = text.split(":", 1)[1].strip()
    return text


@dataclass(frozen=True)
class PromptFrame:
    lines: tuple[str, ...]
    complete: bool
    prompt: str = ""


class CommandChannel:
    """Send one game command and collect telnet lines until the playing prompt returns.

    Also answers the server login and paging gates that arrive before that prompt.
    `replace_existing` is sent when the character is already playing. `Y` takes the link.
    `N` declines it and raises SessionDeclined.
    """

    def __init__(self, client, timeout_s: float = 5.0, poll_interval_s: float = 0.05, replace_existing: str = "Y", clock: Optional[Callable[[], float]] = None, sleep: Optional[Callable[[float], None]] = None):
        self.client = client
        self.timeout_s = timeout_s
        self.poll_interval_s = poll_interval_s
        self.replace_existing = _yes_or_no(replace_existing)
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        self.saw_prompt = False
        self.last_prompt = ""
        self.drained_frames: list[PromptFrame] = []
        self.last_send_at = self._clock()
        self.exchange_pending = False

    @property
    def idle_s(self) -> float:
        return self._clock() - self.last_send_at

    def exchange(self, command: str, timeout_s: Optional[float] = None, *, response_ready=None, on_unsolicited=None) -> list[str]:
        self.last_send_at = self._clock()
        self.exchange_pending = True
        if response_ready is None:
            self.client.send_line(command)
            lines = self.read_until_prompt(timeout_s)
            if not self.saw_prompt:
                raise PromptTimeout(f"No playing prompt after {command}.", lines)
            return lines
        wait_s = self.timeout_s if timeout_s is None else timeout_s
        deadline = self._clock() + wait_s
        self.client.send_line(command)
        while True:
            lines = self.read_until_prompt(timeout_s, deadline=deadline)
            if not self.saw_prompt:
                raise PromptTimeout(f"No playing prompt with the expected reply after {command}.", lines)
            if response_ready(lines):
                return lines
            self.exchange_pending = True
            if on_unsolicited is not None:
                on_unsolicited(PromptFrame(tuple(lines), True, self.last_prompt))
            if self._clock() >= deadline:
                raise PromptTimeout(f"No expected reply after {command}.")

    def drain(self) -> list[str]:
        """Return lines already queued. A playing prompt is kept on `last_prompt` and left out of the list."""
        lines: list[str] = []
        frame: list[str] = []
        self.drained_frames = []
        while True:
            line = self.client.poll_line()
            if line is None:
                if frame:
                    self.drained_frames.append(PromptFrame(tuple(frame), False))
                return lines
            if is_prompt(line):
                self.saw_prompt = True
                self.exchange_pending = False
                self.last_prompt = line.strip()
                self.drained_frames.append(PromptFrame(tuple(frame), True, self.last_prompt))
                frame = []
                continue
            try:
                if self._answer_gate(line):
                    continue
            except PlayError as exc:
                self.drained_frames.append(PromptFrame(tuple(frame + exc.lines), False))
                raise
            lines.append(line)
            frame.append(line)

    def read_until_prompt(self, timeout_s: Optional[float] = None, *, deadline: float | None = None) -> list[str]:
        wait_s = self.timeout_s if timeout_s is None else timeout_s
        lines: list[str] = []
        idle_deadline = self._clock() + wait_s
        self.saw_prompt = False
        while self._clock() < idle_deadline and (deadline is None or self._clock() < deadline):
            line = self.client.poll_line()
            if line is None:
                if not getattr(self.client, "connected", True):
                    break
                self._sleep(self.poll_interval_s)
                continue
            if is_prompt(line):
                self.saw_prompt = True
                self.exchange_pending = False
                self.last_prompt = line.strip()
                break
            try:
                if self._answer_gate(line):
                    idle_deadline = self._clock() + wait_s
                    continue
            except PlayError as exc:
                exc.lines = lines + exc.lines
                raise
            lines.append(line)
            idle_deadline = self._clock() + wait_s
        return lines

    def _answer_gate(self, line: str) -> bool:
        text = _server_text(line).lower()
        if text.startswith(_PAGER):
            logger.debug("Acknowledging a paged message.")
            self.client.send_line("")
            return True
        if _REPLACE in text or text.startswith(_REPLACE_AGAIN):
            logger.info("Character is already playing. Sending %s.", self.replace_existing)
            self.client.send_line(self.replace_existing)
            if self.replace_existing == "N":
                raise SessionDeclined("Declined to replace the playing character.", [line])
            return True
        if text.startswith(_SAVING):
            raise CharacterSavePending(_server_text(line), [line])
        if any(text.startswith(phrase) for phrase in _REJECTED):
            raise AuthenticationRejected(_server_text(line), [line])
        return False


def _yes_or_no(value: str) -> str:
    answer = str(value or "").strip().lower()
    if answer.startswith("y"):
        return "Y"
    if answer.startswith("n"):
        return "N"
    raise ValueError("replace_existing must be Y or N")
