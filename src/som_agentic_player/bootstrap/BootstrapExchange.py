import logging

from som_agentic_player.text.OutputPatterns import match_output
from som_agentic_player.channel.CommandChannel import PromptFrame
from som_agentic_player.channel.PlayError import PlayError
from som_agentic_player.observe.GameEventObservation import GameEventObservation
from som_agentic_player.observe.HelpReader import parse_command_names
from som_agentic_player.observe.WorldReader import parse_who
from som_agentic_player.observe.ProvisionReading import observe_needs


logger = logging.getLogger(__name__)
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
        # The preceding command already reached its prompt. Lines queued before
        # this send are unsolicited, even when their publisher sends no prompt.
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
        ignored = [line for line in frame.lines if line.strip() in {"You are hungry.", "You are thirsty."}]
        if ignored:
            session = self.observations.memory.session
            raw = session.evidence.append("server_response", origin=self.origin + "_async", lines=ignored, payload={"complete": frame.complete, "prompt": frame.prompt, "ignored_bootstrap_needs": True})
            observe_needs(session.provisions, ignored, raw.observation_id)
            logger.info("Latched %d local hunger/thirst notices during bootstrap exchange; no review or KM work added.", len(ignored))
            frame = PromptFrame(tuple(line for line in frame.lines if line.strip() not in {"You are hungry.", "You are thirsty."}), frame.complete, frame.prompt)
            if not any(line.strip() for line in frame.lines):
                if frame.complete:
                    session.last_prompt = frame.prompt
                self.observations.memory.checkpoint()
                return
        logger.info("Bootstrap retained unsolicited frame: complete=%s lines=%d prompt=%r preview=%r.", frame.complete, len(frame.lines), frame.prompt, [line[:200] for line in frame.lines[:3]])
        notice = all(not line.strip() or match_output("background", line.strip()) is not None for line in frame.lines)
        if frame.complete and notice:
            session = self.observations.memory.session
            raw = session.evidence.append("server_response", origin=self.origin + "_async", lines=frame.lines, payload={"complete": True, "prompt": frame.prompt, "background_notification": True})
            if any(line.strip() for line in frame.lines):
                session.evidence.defer(raw.observation_id, "Unsolicited background notification; no determinate KM facts")
            session.last_prompt = frame.prompt
            self.observations.memory.checkpoint()
            logger.info("Bootstrap retained background evidence %s for operator review; no KM handoff work was added.", raw.observation_id)
        elif frame.complete:
            self.observations.feed(list(frame.lines), "", origin=self.origin + "_async", prompt=frame.prompt)
        else:
            # Preserve the raw notification without inventing a closing prompt,
            # applying partial outcomes, or merging it into the next help page.
            self.observations.receive(list(frame.lines), "", origin=self.origin + "_async", complete=False)
            logger.info("Bootstrap kept %d queued notification lines as local evidence; no prompt wait is needed before the next command.", len(frame.lines))

    def _accepts(self, command: str, lines: list[str]) -> bool:
        self._guard()
        if not any(line.strip() for line in lines):
            return True
        events = GameEventObservation(self.observations.memory, self.observations.knowledge).evaluate(lines)
        if all(event["kind"] in _ASYNC_KINDS or match_output("background", event["text"].strip()) is not None for event in events):
            return False
        if command == "commands":
            return bool(parse_command_names(lines))
        if command == "who":
            return bool(parse_who(lines, set(), "")) or any(line.strip().lower().startswith("players found:") for line in lines)
        if command == "areas":
            return any(match_output("area_row", line) is not None for line in lines)
        return True
