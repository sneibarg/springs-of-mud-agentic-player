import logging
import re

from som_agentic_player.channel.CommandChannel import PromptFrame
from som_agentic_player.channel.PlayError import PlayError, PromptTimeout
from som_agentic_player.observe.GameEventObservation import GameEventObservation
from som_agentic_player.observe.HelpReader import parse_command_names
from som_agentic_player.observe.WorldReader import parse_who


logger = logging.getLogger(__name__)
_BACKGROUND = re.compile(r"^.+ utters? (?:the words?|an incantation)\b|^You (?:are (?:hungry|thirsty)\.|feel .+[.!]$)", re.IGNORECASE)
_AREA_ROW = re.compile(r"^\s*(?:\[[^\]]+\]|\{[^}]+\}|[^:]+:)\s*\S")
_ASYNC_KINDS = {"blank", "utterance", "environment", "arrival", "departure", "exchange", "combat", "social"}


class BootstrapExchange:
    """Keep unsolicited prompt frames out of bootstrap catalog replies."""

    def __init__(self, channel, observations, *, validate=None, origin="bootstrap"):
        self.channel = channel
        self.observations = observations
        self.validate = validate
        self.origin = origin

    def exchange(self, command: str) -> list[str]:
        self._guard()
        try:
            self.channel.drain()
        finally:
            for frame in self.channel.drained_frames:
                self._unsolicited(frame)
        # Finish a frame that started before our send before issuing a command.
        if self.channel.drained_frames and not self.channel.drained_frames[-1].complete:
            try:
                lines = self.channel.read_until_prompt()
            except PlayError as exc:
                self._unsolicited(PromptFrame(tuple(exc.lines), False))
                raise
            self._unsolicited(PromptFrame(tuple(lines), self.channel.saw_prompt, self.channel.last_prompt if self.channel.saw_prompt else ""))
            if not self.channel.saw_prompt:
                raise PromptTimeout(f"No playing prompt before bootstrap command {command}.")
        self._guard()
        try:
            logger.info("Bootstrap sending %r after draining queued frames.", command)
            lines = self.channel.exchange(command, response_ready=lambda reply: self._accepts(command, reply), on_unsolicited=self._unsolicited)
        except PlayError as exc:
            self.observations.receive(exc.lines, command, origin=self.origin, complete=False)
            raise
        self._guard()
        return lines

    def _guard(self) -> None:
        if self.validate is not None:
            self.validate()

    def _unsolicited(self, frame: PromptFrame) -> None:
        self._guard()
        logger.info("Bootstrap retained unsolicited frame: complete=%s lines=%d prompt=%r preview=%r.", frame.complete, len(frame.lines), frame.prompt, [line[:200] for line in frame.lines[:3]])
        self.observations.feed(list(frame.lines), "", origin=self.origin + "_async", prompt=frame.prompt, complete=frame.complete)

    def _accepts(self, command: str, lines: list[str]) -> bool:
        self._guard()
        if not command or not any(line.strip() for line in lines):
            return True
        events = GameEventObservation(self.observations.memory, self.observations.knowledge).evaluate(lines)
        if all(event["kind"] in _ASYNC_KINDS or _BACKGROUND.search(event["text"].strip()) for event in events):
            return False
        if command == "commands":
            return bool(parse_command_names(lines))
        if command == "who":
            return bool(parse_who(lines, set(), "")) or any(line.strip().lower().startswith("players found:") for line in lines)
        if command == "areas":
            return any(_AREA_ROW.match(line) for line in lines)
        return True
