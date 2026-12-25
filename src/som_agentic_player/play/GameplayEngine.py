import logging
from dataclasses import asdict

from som_agentic_player.text.OutputPatterns import match_output
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.PlayOutcome import PlayOutcome
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.knowledge.InferenceCoordinator import InferenceCoordinator
from som_agentic_player.knowledge.LevelGoal import LevelGoal
from som_agentic_player.knowledge.LevelQuestion import LevelQuestion, MobileReading, clamp_notch, order_readings
from som_agentic_player.play.KnowledgeGameplay import KnowledgeGameplay
from som_agentic_player.play.ProvisionGameplay import ProvisionGameplay
from som_agentic_player.play.TrainingGameplay import TrainingGameplay
from som_agentic_player.observe.ObservationPipeline import ObservationPipeline
from som_agentic_player.channel.PlayError import PlayError
from som_agentic_player.evidence.RoomAssertion import room_assertions
from som_agentic_player.observe.ScanReading import ScanReading
from som_agentic_player.session.SessionKeepalive import SessionKeepalive

logger = logging.getLogger(__name__)

_DIRECTIONS = {"north", "south", "east", "west", "up", "down"}
_REFUSED = {"quit", "delete", "murder", "steal", "password", "!"}
_TRAVEL_WHILE_FIGHTING = _DIRECTIONS | {"kill", "recall"}
_EXHAUSTED_HUNT = {12, 14}
_DELIBERATE_WAIT = {1, 11}
_WAIT_PACE = {"ahead", "on", "open", "sampling"}
_REPOP_HOLD = _DIRECTIONS | {"recall", "where"}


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
        self.keepalive = SessionKeepalive(channel, self.observations, validate=handoff.guard if handoff is not None else None)
        self.goal = goal
        self.flee_hp = flee_hp
        self._decision_request = None
        self._proposal = None
        self.learned = KnowledgeGameplay(memory, knowledge)
        self.provisions = ProvisionGameplay(memory, knowledge, self.learned)
        self.training = TrainingGameplay(memory, knowledge, self.learned)
        if player is not None:
            self.knowledge.bind_queries(memory, player, handoff, inputs=lambda: {"goal": asdict(self.goal) if self.goal is not None else None, "flee_hp": self.flee_hp})
        if room_current and not self.memory.session.room.name:
            self._take_known_room()

    def step(self) -> str:
        """Drain, choose at most one command, and observe its reply. A wait returns an empty string and can record why."""
        progress = self.memory.session.progress
        deaths_before_step = progress.deaths
        if not self.observe():
            return ""
        self.memory.session.intent.outcome = None
        if progress.score_count > 0:
            progress.score_steps += 1
        self._decision_request = None
        self._proposal = None
        command = self._act()
        if progress.finish_step(deaths_before_step):
            self.memory.checkpoint()
        return command

    def _act(self) -> str:
        command = self._choose()
        if self._decision_request is not None and not self._decision_request.action_ready():
            return ""
        if not command or not self._authorized():
            return ""
        if self._proposal is not None and (not self._accepted(command) or any(not self.knowledge.is_current(result) for result in self._proposal.conclusions)):
            return ""
        if self._proposal is not None and self._proposal.investigation_id:
            self.memory.session.intent.investigated.append(self._proposal.investigation_id)
        if self._proposal is not None and self._proposal.provision_context:
            state = self.memory.session.provisions
            if self.provisions.context() != self._proposal.provision_context:
                return ""
            state.sent(command, self.memory.session.room)
            state.task["active_command"] = command
        if self._proposal is not None and self._proposal.training_context:
            training = self.memory.session.training
            if self.training.context() != self._proposal.training_context:
                return ""
            training.sent(command, self.memory.session.room)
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
        deaths = self.memory.session.progress.deaths
        self.observations.feed(lines, command, origin="gameplay", prompt=self.channel.last_prompt)
        if not self._authorized():
            return ""
        if self.memory.session.progress.deaths == deaths:
            self._note_sent(command, lines)
        if self.memory.session.explore.enabled:
            self._remember_explored_room()
        self.memory.session.pending_action = None
        self.memory.checkpoint()
        logger.info("Play step sent %s.", command)
        return command

    def observe(self) -> bool:
        """Fold queued frames without choosing a gameplay action; report a clean boundary."""
        if not self._authorized():
            return False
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
            deaths = self.memory.session.progress.deaths
            self.observations.feed(lines, command, origin="gameplay", prompt=prompt, complete=complete)
            if complete and pending is not None:
                if self.memory.session.progress.deaths == deaths:
                    self._note_sent(command, response)
                if self.memory.session.explore.enabled:
                    self._remember_explored_room()
                self.memory.session.pending_action = None
                self.memory.checkpoint()
        if drain_error is not None:
            raise drain_error
        if self.memory.session.pending_action is not None or self.memory.session.observation_lines:
            return False
        return True

    def _choose(self) -> str:
        hit = self._prompt_hit()
        if self.memory.session.combat.fighting and hit is not None and hit <= self.flee_hp and self._known("flee"):
            return "flee"
        if self.memory.session.combat.has_uninvited_threat():
            return self._leave()
        if self.memory.session.combat.fighting:
            self._note("hold", "combat", "fighting", "combat ends")
            return ""
        if self.memory.session.room.refresh_required:
            return "look" if not self.memory.session.look_unread and self._known("look") else ""
        if (not self.memory.session.room.current or self.memory.session.room.refresh_required) and not self.memory.session.look_unread and self._known("look"):
            return "look"
        provision = self.provisions.choose()
        if provision is not None:
            self._proposal = provision
            return provision.command
        training = self.training.choose()
        if training is not None:
            self._proposal = training
            return training.command
        if self.memory.session.explore.enabled:
            return self._explore()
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

    def _explore(self) -> str:
        """Cautious scans each exit. Steady scans the room once. Bold takes the first exit."""
        visit = self.memory.session.room
        explore = self.memory.session.explore
        if visit.current and not visit.presence_complete and not self.memory.session.look_unread and self._known("look"):
            return "look"
        self._remember_explored_room()
        if not visit.current:
            return ""
        if explore.risk == "bold":
            return self._open_exit()
        if not self._known("scan"):
            return ""
        if explore.scanned_visit_id != visit.visit_id:
            explore.scanned_visit_id = visit.visit_id
            explore.around_scanned = False
            explore.scanned_directions = []
            explore.occupied_directions = []
            explore.clear_directions = []
        if explore.risk == "steady":
            return "scan" if not explore.around_scanned else self._clear_exit()
        for direction in visit.untried():
            if not self._known(direction):
                continue
            if direction in explore.clear_directions:
                return direction
            if direction not in explore.scanned_directions:
                return f"scan {direction}"
        return ""

    def _open_exit(self) -> str:
        for direction in self.memory.session.room.untried():
            if self._known(direction):
                return direction
        return ""

    def _clear_exit(self) -> str:
        explore = self.memory.session.explore
        for direction in self.memory.session.room.untried():
            if direction in explore.clear_directions and self._known(direction):
                return direction
        return ""

    def _avoid_direction(self, direction: str, names: list[str]) -> bool:
        """Skip an exit only when a scanned mobile is already known to be aggressive and this exit is untraveled."""
        if self._direction_traveled(direction):
            return False
        return any(self._known_aggressive_mobile(name) for name in names)

    def _direction_traveled(self, direction: str) -> bool:
        visit = self.memory.session.room
        if direction in visit.tried:
            return True
        room = self.memory.room_by_id(visit.room_id) if visit.room_id else None
        if room is None:
            return False
        return any(entry.direction == direction and bool(entry.destination_id) for entry in room.exit_records)

    def _known_aggressive_mobile(self, name: str) -> bool:
        cleaned = name.strip().lower()
        return any(being.aggressive is True and being.name.lower() == cleaned for being in self.memory.mobiles())

    def _remember_explored_room(self) -> None:
        explore = self.memory.session.explore
        visit = self.memory.session.room
        if not explore.enabled or not visit.current or not visit.presence_complete or not visit.room_id or visit.room_id in explore.room_ids:
            return
        player_name = self._assertion_player()
        if not player_name:
            return
        rooms = []
        for identifier in [*explore.room_ids, visit.room_id]:
            room = self.memory.room_by_id(identifier)
            if room is None:
                return
            rooms.append(room)
        try:
            expressions = room_assertions(player_name, rooms)
        except ValueError as exc:
            logger.warning("Explored room was not stored for KM: %s", exc)
            return
        explore.room_ids.append(visit.room_id)
        explore.assertions = expressions

    def _assertion_player(self) -> str:
        if self.player is not None and getattr(self.player, "name", ""):
            return self.player.name
        identity = self.memory.session.identity
        return identity.player_name if identity is not None else ""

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
            question = LevelQuestion(self.goal, self.memory.session.progress, self._readings(), self.memory.session.room.untried(), areas_known=bool(self.knowledge.areas) or self.memory.session.areas_unread, flee_hp=self.flee_hp, combat=self.memory.session.combat, request=request, repop_room=self._produced_kill())
            results = coordinator.evaluate(question)
            decision = LevelQuestion.read(results)
            if not coordinator.accept(results, lambda: self._apply_decision(decision)):
                return ""
        except (KmError, ValueError) as exc:
            logger.warning("KM level question was not applied: %s", exc)
            return ""
        self._decision_request = coordinator
        rejected = []
        for attempt in decision.attempts:
            command = attempt.command()
            accepted = self._accepted(command) if command else ""
            if not accepted:
                if command:
                    rejected.append(command)
                continue
            if self._repop_holds(decision, accepted):
                self._note("hold", "repop", self._wait_evidence(decision), "a mobile arrives or the pace is behind")
                return ""
            return accepted
        blocked = [command for command in rejected if self._blocked(command)]
        if blocked and decision.rule not in _DELIBERATE_WAIT:
            return self._after_block(decision, blocked)
        if rejected and decision.rule == 11:
            self._note("blocked", "unavailable", ", ".join(rejected), "that command is available again")
            return ""
        if rejected and decision.rule not in _EXHAUSTED_HUNT | _DELIBERATE_WAIT:
            return ""
        return self._exhausted_leave(decision)

    def _after_block(self, decision, rejected: list[str]) -> str:
        """A blocked hunt tries an untried exit, then the exhausted-room leave."""
        if not self._repop_waits(decision):
            for direction in self.memory.session.room.untried():
                command = self._accepted(direction)
                if command:
                    return command
        command = self._exhausted_leave(decision, force=True)
        if command:
            return command
        self._note("blocked", "unavailable", ", ".join(rejected), "that command is available again")
        return ""

    def _produced_kill(self) -> bool:
        visit = self.memory.session.room
        room = self.memory.room_by_id(visit.room_id) if visit.current and visit.room_id else None
        return room is not None and room.repop_room

    def _repop_waits(self, decision) -> bool:
        return self._produced_kill() and decision.pace in _WAIT_PACE

    def _repop_holds(self, decision, command: str) -> bool:
        return self._repop_waits(decision) and command.split(maxsplit=1)[0].lower() in _REPOP_HOLD

    def _wait_evidence(self, decision) -> str:
        rule = decision.rule if decision.rule is not None else ""
        return f"rule {rule} pace {decision.pace or 'unknown'}"

    def _note(self, kind: str, reason: str, evidence: str, reconsideration: str) -> None:
        goal = f"level {self.goal.target_level}" if self.goal is not None else ""
        self.memory.session.intent.outcome = PlayOutcome(kind, reason, goal, evidence, reconsideration)

    def _exhausted_leave(self, decision, *, force: bool = False) -> str:
        """Save a missing checkpoint, then recall, then where. A met goal stays a wait. A room that has produced a kill stays a wait when the pace is ahead, on, open, or sampling."""
        if not force and decision.rule == 1:
            self._note("goal", "met", "rule 1", "a new goal")
            return ""
        if not force and (decision.rule == 11 or self._repop_waits(decision)):
            self._note("hold", "repop", self._wait_evidence(decision), "a mobile arrives or the pace is behind")
            return ""
        if not force and decision.rule not in _EXHAUSTED_HUNT:
            self._note("yield", "nothing to hunt", f"rule {decision.rule}", "a mobile, an exit, or a leave command")
            return ""
        if self.memory.session.progress.saves == 0:
            command = self._accepted("save")
            if command:
                return command
        for command in ("recall", "where"):
            accepted = self._accepted(command)
            if accepted:
                return accepted
        if not force:
            self._note("yield", "nothing to hunt", f"rule {decision.rule}", "a leave command becomes available")
        return ""

    def _apply_decision(self, decision) -> None:
        progress = self.memory.session.progress
        if progress.death_cooldown_steps:
            progress.prior_notch = "cautious"
            return
        if decision.notch in {"cautious", "steady", "bold"}:
            progress.prior_notch = clamp_notch(decision.notch, self.goal.risk)
        if decision.cooldown is not None and decision.cooldown >= 0:
            progress.cooldown_steps = decision.cooldown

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
        if reason != "shutdown" and self.handoff is not None and (self.memory.session.evidence.pending() or self.memory.session.evidence.review.active_ids() or any(session.recovery_pending for session in self.memory.prior_sessions)) and self._authorized():
            self.keepalive.tick()
        return self.handoff.tick(reason=reason) if self.handoff is not None else None

    def _blocked(self, command: str) -> bool:
        visit = self.memory.session.room
        return self.memory.session.intent.action_key(visit.room_id, command) in self.memory.session.intent.blocked_actions

    def _accepted(self, command: str) -> str:
        verb = command.split(maxsplit=1)[0].lower()
        if verb in _REFUSED:
            return ""
        if self.memory.session.combat.fighting and verb in _TRAVEL_WHILE_FIGHTING:
            return ""
        if not self._known(verb):
            return ""
        if self._blocked(command):
            return ""
        if verb in _DIRECTIONS and not self.memory.session.room.current:
            return ""
        if verb in {"kill", "consider"}:
            target = self.memory.resolve_current_being(command.partition(" ")[2])
            if target is None or target.kind not in {"mobile", "npc"}:
                return ""
            if verb == "kill" and not self._may_attack(target):
                return ""
        return command

    def _may_attack(self, target) -> bool:
        if target.attackable is False:
            return False
        session = self.memory.session
        if not session.progress.death_cooldown_steps:
            return True
        reading = self.memory.consider_for_id(target.being_id)
        return target.being_id in session.room.fresh and reading is not None and reading.outlook == "safe"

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
            if being.kind not in {"mobile", "npc"} or being.attackable is False:
                continue
            consider = self.memory.consider_for_id(being.being_id)
            fresh = being.being_id in self.memory.session.room.fresh
            outlook = consider.outlook if fresh and consider is not None else ""
            found.append(MobileReading(name=being.name, outlook=outlook, fresh=bool(outlook) and outlook != "unknown"))
        return order_readings(found)

    def _observe(self, lines: list[str], command: str) -> None:
        self.observations.receive(lines, command, origin="gameplay", prompt=self.channel.last_prompt)

    def _note_sent(self, command: str, lines: list[str]) -> None:
        verb, _, argument = command.partition(" ")
        verb = verb.lower()
        if verb == "kill" and argument:
            pending = self.memory.session.pending_action
            if pending is not None and pending.target_id and pending.target_id in self.memory.session.room.occupant_ids and not any("not here" in line.lower() or "can't" in line.lower() or "cannot" in line.lower() for line in lines):
                self.memory.session.combat.engage(pending.target_id)
        elif verb == "flee" and not self.memory.session.room.current and any("you flee" in line.lower() for line in lines) and match_output("movement_refusal", "\n".join(lines)) is None:
            self.memory.session.combat.leave_fight()
        elif verb == "scan":
            direction = argument.strip().lower()
            visit = self.memory.session.room
            if direction in _DIRECTIONS:
                reading = ScanReading.parse(lines)
                occupied = None if reading is None or reading.direction != direction else self._avoid_direction(direction, reading.names)
                self.memory.session.explore.note_direction(visit.visit_id, direction, occupied)
            elif not direction:
                survey = ScanReading.survey(lines)
                exits = list(visit.exits)
                occupied = None if survey is None else [item for item in exits if self._avoid_direction(item, survey.get(item, []))]
                self.memory.session.explore.note_survey(visit.visit_id, exits, occupied)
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
        match = match_output('prompt_hit', self.memory.session.last_prompt)
        if match is not None:
            return int(match["hit"])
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
