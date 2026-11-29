import logging
import re
from dataclasses import asdict

from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.play.InferenceCoordinator import InferenceCoordinator
from som_agentic_player.play.LevelGoal import LevelGoal
from som_agentic_player.play.LevelQuestion import LevelQuestion, MobileReading, clamp_notch
from som_agentic_player.play.KnowledgeGameplay import KnowledgeGameplay
from som_agentic_player.play.ObservationPipeline import ObservationPipeline
from som_agentic_player.play.PlayError import PlayError

logger = logging.getLogger(__name__)

_DIRECTIONS = {"north", "south", "east", "west", "up", "down"}
_REFUSED = {"quit", "delete", "murder", "steal", "password", "!"}
_TRAVEL_WHILE_FIGHTING = _DIRECTIONS | {"kill", "recall"}
_MOVEMENT_REFUSAL = re.compile(r"cannot go|can['’]t go|couldn['’]t escape|could not escape|is closed|is locked|too exhausted|not enough movement", re.IGNORECASE)
_PROMPT_HIT = re.compile(r"<\s*(?P<hit>\d+)\s*hp\b", re.IGNORECASE)


class GameplayEngine:
    """One observe-decide-act step on the drive thread.

    Observe drains telnet lines and folds a score or a look into the clock.
    Decide asks the player's situation when one was given, and otherwise asks
    one baseline question from the loaded KM library. Act sends the first
    command that question licenses, or sends nothing. The next step sees the
    reply before it asks again.
    """

    def __init__(self, channel, memory, knowledge, km, *, goal: LevelGoal | None = None, room_current: bool = False, flee_hp: int = 20, player=None, handoff=None):
        self.channel = channel
        self.memory = memory
        self.knowledge = knowledge
        self.observations = ObservationPipeline(memory, knowledge)
        self.km = km
        self.player = player
        self.handoff = handoff
        self.goal = goal
        self.flee_hp = flee_hp
        self._decision_request = None
        self._proposal = None
        self.learned = KnowledgeGameplay(memory, knowledge)
        if player is not None:
            self.knowledge.bind_queries(memory, player, handoff, inputs=lambda: {"goal": asdict(self.goal) if self.goal is not None else None, "flee_hp": self.flee_hp})
        if room_current and not self.memory.session.room.name:
            self._take_known_room()

    def step(self) -> str:
        """Drain, choose at most one command, and observe its reply. A wait returns an empty string."""
        if not self._authorized():
            return ""
        drain_error = None
        try:
            self.channel.drain()
        except PlayError as exc:
            drain_error = exc
        for frame in self.channel.drained_frames:
            lines, complete, prompt = list(frame.lines), frame.complete, frame.prompt
            pending = self.memory.session.pending_action
            command = pending.command if pending is not None else ""
            response = self.memory.session.observation_lines + list(lines)
            self.observations.feed(lines, command, origin="gameplay", prompt=prompt, complete=complete)
            if complete and pending is not None:
                self._note_sent(command, response)
                self.memory.session.pending_action = None
                self.memory.checkpoint()
        if drain_error is not None:
            raise drain_error
        if self.memory.session.pending_action is not None or self.memory.session.observation_lines:
            return ""
        if self.memory.session.progress.score_count > 0:
            self.memory.session.progress.score_steps += 1
        self._decision_request = None
        self._proposal = None
        command = self._choose()
        if self._decision_request is not None and not self._decision_request.action_ready():
            return ""
        if not command or not self._authorized():
            return ""
        if self._proposal is not None and (not self._accepted(command) or any(not self.knowledge.is_current(result) for result in self._proposal.conclusions)):
            return ""
        if self._proposal is not None and self._proposal.investigation_id:
            self.memory.session.intent.investigated.append(self._proposal.investigation_id)
        verb, _, argument = command.partition(" ")
        target = self.memory.resolve_current_being(argument) if verb in {"kill", "consider"} else None
        self.memory.session.pending_action = PendingAction(command, target_id=target.being_id if target is not None else "", room_id=self.memory.session.room.room_id)
        self.memory.checkpoint()
        if verb in _DIRECTIONS or verb in {"flee", "recall"}:
            self.memory.session.room.depart(verb if verb in _DIRECTIONS else "")
            self.memory.session.look_unread = False
        if verb == "kill":
            self.memory.session.room.fresh.clear()
        try:
            lines = self.channel.exchange(command)
        except PlayError as exc:
            self.observations.feed(exc.lines, command, origin="gameplay", complete=False)
            raise
        self.memory.session.pending_action.response_received = True
        self.observations.feed(lines, command, origin="gameplay", prompt=self.channel.last_prompt)
        if not self._authorized():
            return ""
        self._note_sent(command, lines)
        self.memory.session.pending_action = None
        self.memory.checkpoint()
        logger.info("Play step sent %s.", command)
        return command

    def _choose(self) -> str:
        hit = self._prompt_hit()
        if self.memory.session.combat.fighting and hit is not None and hit <= self.flee_hp and self._known("flee"):
            return "flee"
        if self.memory.session.combat.has_uninvited_threat():
            return self._leave()
        if self.memory.session.room.refresh_required:
            return "look" if not self.memory.session.look_unread and self._known("look") else ""
        if (not self.memory.session.room.current or self.memory.session.room.refresh_required) and not self.memory.session.look_unread and self._known("look"):
            return "look"
        if self.player is not None and self.memory.session.intent.wanted_item_ids and self.memory.session.progress.score_count == 0:
            return "score" if not self.memory.session.score_unread and self._known("score") else ""
        if self.player is not None and (self.memory.session.intent.destination_id or self.memory.session.intent.wanted_item_ids):
            self._proposal = self.learned.choose(self.goal)
            if self._proposal is not None:
                return self._proposal.command
            if self.memory.session.intent.wanted_item_ids or self.memory.session.intent.destination_id:
                return ""
        if self.goal is None or (self.km is None and self.player is None):
            return ""
        if self.memory.session.progress.score_count == 0 and not self.memory.session.score_unread and self._known("score"):
            return "score"
        if self.memory.session.progress.score_count == 0:
            return ""
        if self.player is not None:
            self._proposal = self.learned.choose(self.goal)
            if self._proposal is not None:
                return self._proposal.command
        return self._licensed_command()

    def travel_to(self, room_id: str) -> None:
        if self.memory.room_by_id(room_id) is None:
            raise ValueError("Travel requires an observed room identity")
        self.memory.session.intent.destination_id = room_id

    def recover_gear(self, item_ids, *, reserve: int = 0) -> None:
        if type(reserve) is not int or reserve < 0:
            raise ValueError("Gear reserve must be a nonnegative integer")
        wanted = list(item_ids)
        if any(not isinstance(identifier, str) or not identifier for identifier in wanted):
            raise ValueError("Gear recovery requires item identities")
        self.memory.session.intent.wanted_item_ids = list(dict.fromkeys(wanted))
        self.memory.session.intent.reserve = reserve

    def _licensed_command(self) -> str:
        coordinator = InferenceCoordinator(self.memory, self.knowledge, inputs=lambda: {"goal": asdict(self.goal) if self.goal is not None else None, "flee_hp": self.flee_hp}, player=self.player, km=self.km, handoff=self.handoff)
        try:
            request = coordinator.begin()
            question = LevelQuestion(self.goal, self.memory.session.progress, self._readings(), self.memory.session.room.untried(), areas_known=bool(self.knowledge.areas) or self.memory.session.areas_unread, flee_hp=self.flee_hp, combat=self.memory.session.combat, request=request)
            results = coordinator.evaluate(question)
            decision = LevelQuestion.read(results)
            if not coordinator.accept(results, lambda: self._apply_decision(decision)):
                return ""
        except (KmError, ValueError) as exc:
            logger.warning("KM level question was not applied: %s", exc)
            return ""
        self._decision_request = coordinator
        for attempt in decision.attempts:
            command = self._accepted(attempt.command())
            if command:
                return command
        return ""

    def _apply_decision(self, decision) -> None:
        if decision.notch in {"cautious", "steady", "bold"}:
            self.memory.session.progress.prior_notch = clamp_notch(decision.notch, self.goal.risk)
        if decision.cooldown is not None and decision.cooldown >= 0:
            self.memory.session.progress.cooldown_steps = decision.cooldown

    def _authorized(self) -> bool:
        if self.handoff is None:
            return True
        try:
            self.handoff.guard()
            return True
        except (KmError, LookupError) as exc:
            if self.handoff.state.last_error != str(exc):
                logger.warning("Play paused because session authorization changed: %s", exc)
            self.handoff.state.last_error = str(exc)
            return False

    def maintain(self, *, reason: str = "periodic"):
        return self.handoff.tick(reason=reason) if self.handoff is not None else None

    def _accepted(self, command: str) -> str:
        verb = command.split(maxsplit=1)[0].lower()
        if verb in _REFUSED:
            return ""
        if self.memory.session.combat.fighting and verb in _TRAVEL_WHILE_FIGHTING:
            return ""
        if not self._known(verb):
            return ""
        if self.memory.session.intent.action_key(self.memory.session.room.room_id, command) in self.memory.session.intent.blocked_actions:
            return ""
        if verb in _DIRECTIONS and not self.memory.session.room.current:
            return ""
        if verb in {"kill", "consider"}:
            target = self.memory.resolve_current_being(command.partition(" ")[2])
            if target is None or target.kind not in {"mobile", "npc"}:
                return ""
        return command

    def _leave(self) -> str:
        for direction in self.memory.session.room.untried() if self.memory.session.room.current else []:
            if self._known(direction):
                return direction
        if self._known("flee"):
            return "flee"
        return ""

    def _readings(self) -> list[MobileReading]:
        found = []
        for being in self.memory.current_beings():
            if being.kind != "mobile":
                continue
            consider = self.memory.consider_for_id(being.being_id)
            fresh = being.being_id in self.memory.session.room.fresh
            outlook = consider.outlook if fresh and consider is not None else ""
            found.append(MobileReading(name=being.name, outlook=outlook, fresh=bool(outlook) and outlook != "unknown"))
        found.sort(key=lambda reading: reading.name.lower())
        return found

    def _observe(self, lines: list[str], command: str) -> None:
        self.observations.receive(lines, command, origin="gameplay", prompt=self.channel.last_prompt)

    def _note_sent(self, command: str, lines: list[str]) -> None:
        verb, _, argument = command.partition(" ")
        verb = verb.lower()
        if verb == "kill" and argument:
            pending = self.memory.session.pending_action
            if pending is not None and pending.target_id and pending.target_id in self.memory.session.room.occupant_ids and not any("not here" in line.lower() or "can't" in line.lower() or "cannot" in line.lower() for line in lines):
                self.memory.session.combat.engage(pending.target_id)
        elif verb == "flee" and (self.memory.session.room.current or any("you flee" in line.lower() for line in lines)) and not _MOVEMENT_REFUSAL.search("\n".join(lines)):
            self.memory.session.combat.leave_fight()
        elif verb == "save":
            self.memory.session.progress.saves += 1
        elif verb == "rest":
            self.memory.session.combat.position = "resting"
        elif verb == "stand":
            self.memory.session.combat.position = "standing"
        elif verb == "look" and not self.memory.session.room.current:
            self.memory.session.look_unread = True
        elif verb == "score" and self.memory.session.progress.score_count == 0:
            self.memory.session.score_unread = True

    def _prompt_hit(self) -> int | None:
        match = _PROMPT_HIT.search(self.memory.session.last_prompt)
        if match is not None:
            return int(match.group("hit"))
        return self.memory.session.combat.hit

    def _known(self, verb: str) -> bool:
        cleaned = verb.strip().lower()
        if not cleaned:
            return False
        return self.memory.session.command_available(cleaned)

    def _take_known_room(self) -> None:
        room = getattr(self.knowledge, "room", None)
        name = str(getattr(room, "name", "") or "").strip()
        if not name:
            self.memory.session.room.current = False
            return
        self.memory.observe_room(name, description=getattr(room, "description", None), exits=[str(exit_name).strip().lower() for exit_name in (getattr(room, "exits", []) or []) if str(exit_name).strip()])
