from dataclasses import asdict
import logging

from som_agentic_player.text.OutputPatterns import match_output
from som_agentic_player.observe.HelpReader import parse_command_names, parse_help
from som_agentic_player.observe.MemoryObservation import apply_room_observation, observe_line, parse_score
from som_agentic_player.observe.HealerReader import healer_menu_speaker, visible_healer
from som_agentic_player.observe.WorldReader import parse_areas, parse_room, parse_who
from som_agentic_player.observe.OutcomeObservation import OutcomeObservation
from som_agentic_player.observe.GameEventObservation import GameEventObservation
from som_agentic_player.observe.OutputFrame import OutputFrame
from som_agentic_player.memory.ConsiderOpponent import parse_consider

_DIRECTIONS = {"north", "south", "east", "west", "up", "down"}
logger = logging.getLogger(__name__)


class ObservationPipeline:
    """Fold all server observations and queue immutable evidence on the drive thread."""

    def __init__(self, memory, knowledge, *, agent_character_names=(), self_character=""):
        self.memory = memory
        self.knowledge = knowledge
        self.agent_character_names = set(agent_character_names) or {player.name for player in knowledge.players.values() if player.agentic}
        self.self_character = self_character or next((player.name for player in knowledge.players.values() if player.self_character), "")

    def feed(self, lines: list[str], command: str, *, origin: str, prompt: str = "", complete: bool = True):
        """Retain fragments without applying outcomes until their own closing prompt."""
        session = self.memory.session
        if not complete:
            session.observation_lines.extend(lines)
            raw = session.evidence.append("server_response", origin=origin, command=command, lines=lines, payload={"prompt": "", "complete": False})
            session.observation_source_ids.append(raw.observation_id)
            self.memory.checkpoint()
            return raw
        combined = session.observation_lines + list(lines)
        sources = tuple(session.observation_source_ids)
        session.observation_lines.clear()
        session.observation_source_ids.clear()
        return self.receive(combined, command, origin=origin, prompt=prompt, source_ids=sources)

    def receive(self, lines: list[str], command: str, *, origin: str, prompt: str = "", allow_partial_room: bool = False, complete: bool = True, source_ids=()):
        journal = self.memory.session.evidence
        origin_room_id = self.memory.session.room.movement_origin_id
        raw = journal.append("server_response", origin=origin, command=command, lines=lines, source_ids=source_ids, payload={"prompt": prompt, "complete": complete})
        bootstrapping = self.memory.session.bootstrap.status in {"collecting", "awaiting_acceptance", "blocked"}
        if bootstrapping and not command and any(line.strip() for line in lines) and all(not line.strip() or line.strip() in {"You are hungry.", "You are thirsty."} for line in lines):
            if prompt:
                self.memory.session.last_prompt = prompt
            self.memory.checkpoint()
            logger.info("Ignored bootstrap hunger/thirst frame %s: lines=%d; no review or KM work added.", raw.observation_id, len(lines))
            return raw
        if not complete:
            if not command and origin.endswith("_async") and any(line.strip() for line in lines):
                journal.defer(raw.observation_id, "Incomplete unsolicited frame; interpretation is indeterminate")
            self.memory.checkpoint()
            return raw
        if not command and self.memory.session.pending_action is None and all(not line.strip() or match_output("background", line.strip()) is not None for line in lines):
            if any(line.strip() for line in lines):
                journal.defer(raw.observation_id, "Unsolicited background notification; no determinate KM facts")
            if prompt:
                self.memory.session.last_prompt = prompt
            self.memory.checkpoint()
            logger.info("Retained unsolicited background/prompt frame: evidence=%s origin=%s lines=%d review=%s; no KM handoff work added.", raw.observation_id, origin, len(lines), raw.observation_id in journal.review.reasons)
            return raw
        frame = OutputFrame(lines)
        if prompt:
            self.memory.session.last_prompt = prompt
        kind = "observation"
        payload = {}
        service_id = ""
        safety_room_id = ""
        if command == "login":
            self.knowledge.login_lines = list(lines)
            kind = "login"
        elif command == "commands":
            self.memory.observe_commands(parse_command_names(lines))
            kind = "commands"
            payload = {"available": [record.name for record in self.memory.session.available_commands.records()], "commands": [asdict(record) for record in self.memory.command_knowledge.records()]}
        elif command.startswith("help "):
            name = command.partition(" ")[2]
            topic = parse_help(name, lines)
            self.knowledge.remember_help(topic)
            self.knowledge.remember_command(name, help_text=topic.text)
            kind = "help"
            payload = asdict(topic)
        elif command == "help":
            kind = "help_index"
        elif command == "who":
            players = parse_who(lines, self.agent_character_names, self.self_character)
            for player in players:
                self.knowledge.remember_player(player)
            kind = "players"
            payload = {"players": [asdict(player) for player in players]}
        elif command == "areas":
            areas = parse_areas(lines)
            for area in areas:
                self.knowledge.remember_area(area)
            if not areas:
                self.memory.session.areas_unread = True
            kind = "listed_areas"
            payload = {"areas": [asdict(area) for area in areas]}
        if command not in {"login", "commands", "help", "who", "areas"} and not command.startswith("help "):
            events = GameEventObservation(self.memory, self.knowledge)
            evaluated = events.evaluate(lines, frame=frame, command=command)
            # Unknown text is retained for command parsers; quoted speech never becomes feedback.
            output = [line for line, event in zip(lines, evaluated) if event["kind"] not in {"utterance", "social", "environment", "arrival", "departure", "exchange", "combat"}]
            fold_lines = [line for line, event in zip(lines, evaluated) if event["kind"] in {"room_output", "command_output", "unclassified", "presence", "blank"}]
            self._fold(fold_lines, command)
            events.apply(evaluated)
            if command.startswith("consider ") and all(event["kind"] in {"command_output", "blank"} for event in evaluated):
                safety_room_id = self._observe_room_safety(command, fold_lines)
            if command == "heal" and not any(event["kind"] not in {"command_output", "blank"} for event in evaluated):
                service_id = self._observe_healer(lines)
            state_lines = [line for line, event in zip(lines, evaluated) if event["kind"] == "outcome" and not event["superseded_by_room"]]
            OutcomeObservation(self.memory).receive(output, command, raw, ambiguous=any(event["kind"] in {"arrival", "departure", "combat", "unclassified"} or event["kind"] == "outcome" and event["superseded_by_room"] for event in evaluated), state_lines=state_lines)
        else:
            evaluated = [{"index": index, "kind": "command_output", "text": line} for index, line in enumerate(lines)]
        if command == "look" and allow_partial_room and not any(match_output("exit_header", line.strip()) is not None for line in lines):
            self._observe_room(lines, allow_partial=True)
            self.memory.session.room.current = False
            self.memory.session.room.presence_complete = False
        if kind == "observation" and (command == "look" or any(match_output("exit_header", line.strip()) is not None for line in lines)):
            kind = "room"
            visit = self.memory.session.room
            room = self.memory.room_by_id(visit.room_id)
            payload = {"visit": visit.to_review(), "room": room.to_review() if room is not None else None, "beings": [asdict(being) for being in self.memory.current_beings()], "complete": visit.current and visit.presence_complete}
        if kind == "observation":
            payload = {"visit": self.memory.session.room.to_review(), "combat": self.memory.session.combat.to_review(), "progress": asdict(self.memory.session.progress)}
            pending = self.memory.session.pending_action
            if command.startswith("consider "):
                payload["target_id"] = pending.target_id if pending is not None else ""
        if service_id:
            kind = "npc_service"
            payload = {"visit": self.memory.session.room.to_review(), "target_id": service_id, "npc_type": "healer"}
        score = parse_score(lines) if kind == "observation" else None
        if score is not None:
            kind = "score"
            payload["score"] = asdict(score)
        if command.startswith("consider "):
            kind = "consider"
            pending = self.memory.session.pending_action
            target = self.memory.being_by_id(pending.target_id) if pending is not None and pending.target_id else self.memory.resolve_current_being(command.partition(" ")[2])
            reading = self.memory.consider_for_id(target.being_id) if target is not None else None
            payload["target_id"] = target.being_id if target is not None else ""
            payload["reading"] = asdict(reading) if reading is not None else None
        if kind in {"room", "consider", "npc_service", "observation", "score"}:
            # Capture the original edge after confirmed movement/refusal, not just the destination.
            origin_room = self.memory.room_by_id(origin_room_id) if origin_room_id else None
            payload["room_updates"] = [origin_room.to_review()] if origin_room is not None else []
            if safety_room_id and safety_room_id != origin_room_id:
                payload["room_updates"].append(self.memory.room_by_id(safety_room_id).to_review())
            beings = self.memory.current_beings()
            payload["beings"] = [asdict(being) for being in beings]
            payload["fresh_considers"] = {being.being_id: reading.outlook for being in beings if being.being_id in self.memory.session.room.fresh and (reading := self.memory.consider_for_id(being.being_id)) is not None}
        payload["events"] = evaluated
        payload["matches"] = frame.to_review()
        record = journal.append(kind, origin=origin, command=command, source_ids=(raw.observation_id,), payload=payload, transferable=kind not in {"login", "help_index", "players"})
        if kind == "players":
            journal.defer(record.observation_id, "Player roster retained for review pending KM roster support; local player classification remains available")
            logger.info("Queued roster %s for operator review pending KM roster support; it does not block bootstrap acceptance.", record.observation_id)
        if kind == "observation" and not command and any(event.get("kind") == "unclassified" for event in payload.get("events", [])):
            journal.defer(record.observation_id, "Indeterminate server output: unclassified frame text")
            logger.info("Moved indeterminate evidence %s to operator review.", record.observation_id)
        progress = self.memory.session.bootstrap
        if origin == "bootstrap" and progress.status == "collecting" and record.transferable:
            progress.require(record.observation_id)
        self.memory.checkpoint()
        return record

    def enrich(self, name: str, response: str, *, source_id: str, origin: str = "bootstrap", error: str = "", applied: bool = False, payload: dict | None = None):
        details = {"error": error, "applied": applied}
        if name in {"categories", "commands"} or name.startswith("help "):
            details["commands"] = [asdict(command) for command in self.knowledge.command_records()]
        if name.startswith("help "):
            topic = self.knowledge.help_for(name.partition(" ")[2])
            details["help"] = asdict(topic) if topic is not None else None
        details.update(payload or {})
        transferable = applied and (name in {"categories", "commands"} or name.startswith("help "))
        record = self.memory.session.evidence.append("model_enrichment", origin=origin, source="model", command=name, lines=(response,), source_ids=(source_id,), payload=details, transferable=transferable)
        if applied and not transferable:
            self.memory.session.evidence.defer(record.observation_id, "Optional room interpretation retained locally; it does not establish gear ownership or an assessed opportunity")
            logger.info("Retained optional room enrichment %s for local review; server room evidence carries the bootstrap acceptance requirement.", record.observation_id)
        if transferable and self.memory.session.bootstrap.status == "collecting" and origin == "bootstrap":
            self.memory.session.bootstrap.require(record.observation_id)
        self.memory.checkpoint()
        return record

    def _fold(self, lines: list[str], command: str) -> None:
        verb = command.partition(" ")[0]
        full_room = any(match_output("exit_header", line.strip()) is not None for line in lines)
        refused = match_output("movement_refusal", lines[0] if full_room and lines else "\n".join(lines)) is not None
        visit = self.memory.session.room
        if refused and verb in _DIRECTIONS | {"flee", "recall"}:
            if verb in _DIRECTIONS:
                room = self.memory.room_by_id(visit.movement_origin_id)
                if room is not None:
                    for entry in room.exit_records:
                        if entry.direction == verb:
                            if any(match_output("no_exit", line) is not None for line in lines):
                                entry.active = False
                            if any("is closed" in line.lower() or "is locked" in line.lower() for line in lines):
                                entry.requires_open = True
                            if any("is locked" in line.lower() for line in lines):
                                entry.requires_unlock = True
            visit.refuse_movement()
        if full_room:
            origin = visit.movement_origin_id if verb in _DIRECTIONS and not refused else ""
            self._observe_room(lines, new_visit=bool(visit.movement_origin_id), connect_from=origin, direction=verb if origin else "")
        else:
            if verb == "look":
                visit.current = False
                visit.presence_complete = False
                visit.fresh.clear()
            for line in lines:
                kind = "player" if any(line.strip().casefold().startswith(player.name.casefold() + " is here, fighting you!") for player in self.knowledge.players.values()) else None
                being = observe_line(self.memory, line, room_name=visit.name, kind=kind)
                if being is not None:
                    self.memory.session.combat.note_threat(being.being_id)
        self._observe_score(lines)
        if command == "areas":
            found = parse_areas(lines)
            for area in found:
                self.knowledge.remember_area(area)
            if not found:
                self.memory.session.areas_unread = True
        if command.startswith("consider "):
            target = command.split(" ", 1)[1]
            pending = self.memory.session.pending_action
            being = self.memory.being_by_id(pending.target_id) if pending is not None and pending.target_id else self.memory.resolve_current_being(target)
            reading = self.memory.remember_consider(target, lines, kind=being.kind if being is not None else "mobile", being_id=being.being_id if being is not None else None, create_subject=False)
            if being is not None and being in self.memory.current_beings():
                if being.kind != "player" and reading.consider_mark:
                    being.consider_mark = reading.consider_mark
                    if reading.consider_mark in {"shopkeeper", "mota", "pet", "charmed", "mobile"}:
                        being.npc_type = reading.npc_type
                        being.attackable = reading.consider_mark == "mobile"
                    self.knowledge.classify_being(being.name, being.room_name, being.attackable)
                self.memory.session.room.fresh.discard(being.being_id)
                if any(line.strip().lower() == "they're not here." for line in lines):
                    self.memory.session.room.occupant_ids.remove(being.being_id)
                    self.memory.session.room.revision += 1
                    self.memory.session.combat.retain_present(set(self.memory.session.room.occupant_ids))
                if reading.estimated:
                    self.memory.session.room.note_consider(being.being_id)

    def _observe_room_safety(self, command: str, lines: list[str]) -> str:
        visit = self.memory.session.room
        pending = self.memory.session.pending_action
        if not visit.current or not visit.presence_complete or pending is None or pending.command != command or pending.room_id != visit.room_id:
            return ""
        target = self.memory.being_by_id(pending.target_id)
        if target is None or target not in self.memory.current_beings():
            return ""
        reading = parse_consider(command.partition(" ")[2], lines, kind=target.kind)
        room = self.memory.room_by_id(visit.room_id)
        if reading.consider_mark != "room" or room is None:
            return ""
        room.observe_safety(True)
        logger.info("Consider established safe room %s (%s).", room.name, room.room_id)
        return room.room_id

    def _observe_healer(self, lines: list[str]) -> str:
        visit = self.memory.session.room
        pending = self.memory.session.pending_action
        if not visit.current or not visit.presence_complete or pending is None or pending.command != "heal" or pending.room_id != visit.room_id:
            return ""
        healer = visible_healer(self.memory, healer_menu_speaker(lines))
        if healer is not None and healer.consider_mark in {"room", "mota"} and healer.npc_type in {"", "healer"}:
            healer.npc_type = "healer"
            healer.attackable = False
            visit.fresh.discard(healer.being_id)
            self.knowledge.classify_being(healer.name, healer.room_name, False)
            return healer.being_id
        return ""

    def _observe_room(self, lines: list[str], *, new_visit: bool = False, connect_from: str = "", direction: str = "", allow_partial: bool = False) -> None:
        first_line = next((line.strip() for line in lines if line.strip()), "")
        if match_output("exit_header", first_line) is not None:
            self.memory.session.room.current = False
            return
        observation = parse_room(lines, list(self.knowledge.players.values()))
        if observation.complete or allow_partial:
            apply_room_observation(self.memory, observation, new_visit=new_visit, connect_from=connect_from, direction=direction)
            if observation.complete:
                self.memory.session.room.refresh_required = False
            if observation.room.name or observation.room.description or observation.room.exits:
                self.knowledge.room = observation.room
            for being in observation.mobiles:
                self.knowledge.remember_mobile(being)
            for being in observation.npcs:
                self.knowledge.remember_npc(being)
            for player in observation.players_present:
                self.knowledge.note_player_seen(player.name, observation.room.name)
            for being in self.memory.current_beings():
                self.knowledge.classify_being(being.name, being.room_name, being.attackable)

    def _observe_score(self, lines: list[str]) -> None:
        score = parse_score(lines)
        if score is not None:
            self.memory.session.note_score(score.level, score.hours, score.exp_to_level, score.hit, score.max_hit, score.position)

