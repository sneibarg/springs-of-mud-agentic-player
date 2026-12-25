import re

from som_agentic_player.memory.CommandList import CommandList
from som_agentic_player.evidence.EvidenceMapping import EvidenceMapping
from som_agentic_player.evidence.EvidenceProjection import EvidenceProjection
from som_agentic_player.evidence.KmGearEvidence import boolean, required_text, source_forms, state_forms
from som_agentic_player.km.KmSyntax import area_frame, command_frame, frame, goal_view_frame, km_string, now_has, player_frame, seq, token
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.evidence.KmClassRace import forms as class_race_forms
from som_agentic_player.evidence.KmProvisionEvidence import source_forms as provision_forms


class KmEvidenceAdapter:
    """Deterministic player-scoped plans backed by a resumable prefix projection."""

    def __init__(self, player_name: str, *, history=()):
        self.player_name = player_frame(player_name)[1:]
        self.history = tuple(history)
        self._projection = None
        self._projection_player_name = self.player_name

    @property
    def prefix_fingerprint(self) -> str:
        return self._projection.fingerprint if self._projection is not None else ""

    def plan(self, record, journal, *, proceed=None) -> EvidenceMapping | None:
        """Replay the immutable prefix so retries never read newer mutable session state."""
        if record.sequence < 1 or record.sequence > len(journal.records) or journal.records[record.sequence - 1] != record or record.observation_id != f"{journal.stream_id}:{record.sequence}":
            raise ValueError("Evidence must belong to the supplied ordered journal")
        projection = self._projection
        if projection is None or self._projection_player_name != self.player_name or not projection.valid_for(journal, self.history) or len(projection.prefixes[-1]) > record.sequence:
            projection = EvidenceProjection(journal, self.history, self._plan)
            self._projection = projection
            self._projection_player_name = self.player_name
        return projection.plan(record.sequence, proceed=proceed if proceed is not None else lambda: True)

    def _plan(self, record, state) -> EvidenceMapping:
        if record.kind == "server_response" and record.source == "server" and isinstance(record.payload, dict) and record.payload.get("complete") is True:
            state["provision_raw"] = {**state["provision_raw"], record.observation_id: record.command}
        if not record.transferable:
            return self._result(record, (), (), local=True)
        payload = record.payload
        if not isinstance(payload, dict):
            return self._result(record, (), ("Evidence payload must be an object",))
        # Copy only containers this record can mutate. Nested room payloads and
        # frozen command values are never edited by mapping operations.
        original = state.copy()
        if record.kind in {"commands", "help", "model_enrichment"}:
            commands = CommandList()
            commands.replace(state["commands"].records())
            state["commands"] = commands
        if record.kind in {"room", "consider", "npc_service", "observation", "score"}:
            state["rooms"] = state["rooms"].copy()
            state["mobiles"] = state["mobiles"].copy()
            state["npcs"] = state["npcs"].copy()
            state["room_names"] = state["room_names"].copy()
            state["mobile_names"] = state["mobile_names"].copy()
        if record.kind == "gear_sources":
            state["sources"] = state["sources"].copy()
        forms = []
        missing = []
        command_mapping = False
        try:
            if record.kind == "commands":
                for command in CommandList.from_json(payload.get("commands", [])).records():
                    state["commands"].remember(command.name, category=command.category, help_text=command.help_text)
                names = payload["available"]
                if not isinstance(names, list):
                    raise ValueError("Command availability must be an ordered list")
                state["available"] = [command.name for command in CommandList.from_json([{"name": name} for name in names]).records()]
                for name in state["available"]:
                    state["commands"].remember(name)
                forms = self._commands(record, state)
                command_mapping = True
            elif record.kind == "help":
                name = required_text(payload, "command")
                state["commands"].remember(name, help_text=payload.get("text", ""))
                forms = self._commands(record, state)
                command_mapping = True
            elif record.kind == "model_enrichment":
                if not payload.get("applied"):
                    return self._result(record, (), ("unapplied model output",))
                if record.command in {"categories", "commands"} or record.command.startswith("help "):
                    for command in CommandList.from_json(payload["commands"]).records():
                        state["commands"].remember(command.name, category=command.category, help_text=command.help_text)
                    forms = self._commands(record, state)
                    command_mapping = True
                else:
                    missing.append("Room item enrichment does not establish gear ownership or an assessed opportunity")
            elif record.kind == "listed_areas":
                forms, missing = self._areas(record, state)
            elif record.kind in {"room", "consider", "npc_service", "observation", "score"}:
                forms, missing = self._world(record, state)
                if record.kind == "score":
                    missing.append("Score/progress projection belongs to the inference request contract")
                elif record.kind == "observation" and (payload.get("combat") or payload.get("progress")):
                    missing.append("Combat/progress state is not a historical mobile fact")
            elif record.kind == "gear_state":
                if record.source != "server":
                    raise ValueError("Model output cannot confirm a gear state")
                if payload.get("room_id") not in state["rooms"]:
                    raise ValueError("Gear state requires an observed explored room")
                forms = state_forms(self.player_name, record.observation_id, payload, names=WorldFrameNames(self.player_name, state["room_names"], state["mobile_names"]))
            elif record.kind == "experience":
                identifier = required_text(payload, "encounter_id")
                amount = payload.get("amount")
                level = payload.get("level")
                if record.source != "server" or identifier not in state["mobiles"] or type(amount) is not int or type(level) is not int or level < 1:
                    raise ValueError("Experience requires an observed encounter, integer yield, and character level")
                forms = [now_has(state["mobiles"][identifier], [("som-mobile-experience", str(amount)), ("som-mobile-experience-level", str(level))])]
            elif record.kind == "gear_sources":
                if record.source != "server":
                    raise ValueError("Gear opportunities require explicit observation evidence")
                if not isinstance(payload.get("sources"), list) or any(not isinstance(source, dict) for source in payload["sources"]):
                    raise ValueError("Gear sources must be objects in a complete sequence")
                if any(source.get("room_id") not in state["rooms"] for source in payload["sources"]):
                    raise ValueError("Gear sources require observed explored rooms")
                forms = source_forms(self.player_name, record.observation_id, payload, state["sources"], names=WorldFrameNames(self.player_name, state["room_names"], state["mobile_names"]))
            elif record.kind == "provision_sources":
                if record.source != "server" or not record.source_ids or any(identifier not in state["provision_raw"] for identifier in record.source_ids):
                    raise ValueError("Provision sources require attributed server evidence")
                if not isinstance(payload.get("sources"), list) or any(not isinstance(row, dict) for row in payload["sources"]):
                    raise ValueError("Provision sources must be ordered objects")
                if any(identifier not in record.source_ids for row in payload.get("sources", []) for identifier in row.get("source_ids", [])):
                    raise ValueError("Provision source provenance must be linked by its record")
                forms = provision_forms(self.player_name, payload, state, WorldFrameNames(self.player_name, state["room_names"], state["mobile_names"]))
            elif record.kind in {"class_race", "character"}:
                forms = class_race_forms(self.player_name, payload)
            else:
                missing.append(f"No KM mapping for {record.kind}")
            unsupported = sorted({event["kind"] for event in payload.get("events", []) if event.get("kind") in {"environment", "utterance", "social", "exchange", "combat", "arrival", "departure", "unclassified"}})
            if unsupported:
                missing.append("No KM event mapping for " + ", ".join(unsupported))
        except (KeyError, TypeError, ValueError) as exc:
            # A malformed record cannot yield a submit-ready partial list of expressions.
            state.clear()
            state.update(original)
            return self._result(record, (), (str(exc),))
        return self._result(record, forms, missing, mapped_empty=command_mapping)

    def _result(self, record, forms, missing, *, local: bool = False, mapped_empty: bool = False) -> EvidenceMapping:
        status = "local" if local else "partial" if missing and forms else "unsupported" if missing else "mapped" if forms or mapped_empty else "unsupported"
        return EvidenceMapping(record.observation_id, self.player_name, status, tuple(forms), tuple(missing) or (() if forms or local or mapped_empty else ("No supported facts in this observation",)))

    def _commands(self, record, state) -> list[str]:
        forms = []
        rows = state["command_rows"].copy()
        for command in state["commands"].records():
            previous = rows.get(command.name)
            if previous is not None and previous[0] == command:
                continue
            subject = command_frame(self.player_name, command.name)
            rows[command.name] = (command, subject)
            # Replace every mutable slot, including absent fields, so a fresh
            # prefix cannot inherit stale metadata from an earlier session.
            pairs = [("instance-of", "Som-Known-Command"), ("som-command-name", token(command.name)), ("som-command-category", token(command.category.lower()) if command.category else "nil"), ("som-command-help", km_string(command.help_text) if command.help_text else "nil")]
            forms.append(now_has(subject, pairs))
        if state["available"] is not None:
            membership = tuple(rows[name][1] for name in state["available"])
            if membership != state["command_index"]:
                forms.append(now_has(player_frame(self.player_name), [("som-known-command", seq(membership))]))
            state["command_index"] = membership
        state["command_rows"] = rows
        return forms

    def _areas(self, record, state) -> tuple[list[str], list[str]]:
        forms = []
        missing = []
        current = {}
        for area in record.payload["areas"]:
            name = required_text(area, "name")
            subject = area_frame(self.player_name, name)
            current[name.strip().lower()] = subject
            pairs = [("instance-of", "Som-Area"), ("som-area-name", km_string(name))]
            author = area.get("author")
            if author and not isinstance(author, str):
                raise ValueError("An area author must be text")
            pairs.append(("som-area-author", km_string(author) if author else "nil"))
            levels = area.get("level_range", "")
            match = re.fullmatch(r"\s*(\d+)(?:\s*[-–]\s*|\s+)(\d+)\s*", levels) if levels else None
            if match:
                low, high = map(int, match.groups())
                if low > high:
                    raise ValueError("Area level range is reversed")
                pairs.extend([("som-level-low", str(low)), ("som-level-high", str(high))])
            elif levels and levels.strip().lower() not in {"all", "none"}:
                missing.append(f"Unmapped area level range: {levels}")
            if not match:
                pairs.extend([("som-level-low", "nil"), ("som-level-high", "nil")])
            # Listing an area never asserts som-explored, including on later refresh.
            forms.append(now_has(subject, pairs))
        state["areas"] = current
        forms.append(now_has(player_frame(self.player_name), [("som-area", seq(current.values()))]))
        return forms, missing

    def _world(self, record, state) -> tuple[list[str], list[str]]:
        payload = record.payload
        had_npcs = bool(state["npcs"])
        forms = []
        missing = []
        rooms = []
        for room in payload.get("room_updates", []):
            if room.get("room_id") not in state["rooms"]:
                missing.append("Historical snapshots cannot establish an explored room")
            else:
                rooms.append(room)
        if record.kind == "room":
            if not payload.get("complete") or payload.get("room") is None:
                return [], ["Incomplete room observation"]
            rooms.append(payload["room"])
        for room in rooms:
            identifier = required_text(room, "room_id")
            safety = room.get("safe_room")
            if safety is not None and (not isinstance(safety, bool) or record.source != "server"):
                raise ValueError("Room safety requires a server-observed boolean")
            if record.kind != "room" and identifier not in state["rooms"]:
                missing.append("Historical snapshots cannot establish an explored room")
                continue
            state["rooms"][identifier] = room
            state["room_names"].setdefault(identifier, required_text(room, "name"))
        names = WorldFrameNames(self.player_name, state["room_names"], state["mobile_names"])
        # Rebuild indexed map facts from the prefix, including changed forward edges.
        if rooms:
            for identifier, room in state["rooms"].items():
                room_subject = names.room(identifier)
                exits = []
                for entry in room.get("exit_records", []):
                    if not entry.get("active", True):
                        continue
                    subject = names.exit(record.observation_id, required_text(entry, "exit_id"), required_text(entry, "direction"), identifier)
                    exits.append(subject)
                    pairs = [("instance-of", "Som-Room-Exit"), ("som-exit-direction", token(required_text(entry, "direction")))]
                    assessed = all(isinstance(entry.get(key), bool) for key in ("requires_open", "requires_unlock"))
                    for key, slot in (("requires_open", "som-requires-open"), ("requires_unlock", "som-requires-unlock")):
                        if entry.get(key) is not None:
                            pairs.append((slot, boolean(entry[key])))
                    destination = entry.get("destination_id")
                    if destination in state["rooms"] and assessed:
                        pairs.append(("som-exit-to", names.room(destination)))
                    elif destination:
                        missing.append(f"Exit {entry['exit_id']} destination withheld until room and door prerequisites are assessed")
                    forms.append(now_has(subject, pairs))
                pairs = [("instance-of", "Som-Explored-Room"), ("som-place-name", km_string(required_text(room, "name"))), ("som-room-exit", seq(exits))]
                if isinstance(room.get("safe_room"), bool):
                    pairs.append(("som-safe-room", boolean(room["safe_room"])))
                forms.append(now_has(room_subject, pairs))
            forms.append(now_has(player_frame(self.player_name), [("som-explored-room", seq(names.room(identifier) for identifier in state["rooms"]))]))
        beings = payload.get("beings", [])
        for being in beings:
            identifier = required_text(being, "being_id")
            kind = being.get("kind")
            if kind not in {"mobile", "npc", "player"}:
                missing.append(f"Unknown being classification: {identifier}")
                continue
            state["mobile_names"].setdefault(identifier, required_text(being, "name"))
            if kind != "player":
                mark = being.get("consider_mark", "")
                npc_type = being.get("npc_type", "")
                if mark not in {"", "shopkeeper", "mota", "pet", "charmed", "mobile", "room", "refused"} or npc_type not in {"", "shopkeeper", "healer", "trainer", "practitioner", "changer", "pet", "charmed"} or being.get("attackable") is not None and not isinstance(being["attackable"], bool):
                    raise ValueError("Invalid NPC consider classification")
                if (mark or npc_type or being.get("attackable") is not None) and record.source != "server":
                    raise ValueError("NPC classification requires server consider evidence")
                npc = names.npc(identifier, being["name"])
                state["npcs"][identifier] = npc
                pairs = [("instance-of", "Som-Npc"), ("som-npc-name", km_string(being["name"])), ("som-consider-mark", token(mark) if mark else "nil"), ("som-npc-type", token(npc_type) if npc_type else "nil")]
                if npc_type in {"practitioner", "trainer"} and being.get("room_id") in state["rooms"]:
                    pairs.append(("som-mobile-last-room", names.room(being["room_id"])))
                forms.append(now_has(npc, pairs))
            else:
                state["npcs"].pop(identifier, None)
            if being.get("attackable") is False or being.get("consider_mark") in {"shopkeeper", "mota", "pet", "charmed"}:
                state["mobiles"].pop(identifier, None)
                continue
            subject = names.mobile(identifier)
            state["mobiles"][identifier] = subject
            pairs = [("instance-of", "Som-Mobile"), ("som-mobile-name", km_string(required_text(being, "name"))), ("som-player", boolean(kind == "player"))]
            if being.get("room_id") in state["rooms"]:
                pairs.append(("som-mobile-last-room", names.room(being["room_id"])))
            if being.get("aggressive") is not None:
                pairs.append(("som-aggressive", boolean(being["aggressive"])))
            forms.append(now_has(subject, pairs))
        if beings or record.kind == "room":
            forms.append(now_has(player_frame(self.player_name), [("som-known-mobile", seq(state["mobiles"].values()))]))
        if (state["npcs"] or had_npcs) and (beings or record.kind == "room"):
            forms.append(now_has(player_frame(self.player_name), [("som-known-npc", seq(state["npcs"].values()))]))
        visit = payload.get("visit", {})
        if "beings" in payload:
            readings = []
            for being in beings if visit.get("current") else []:
                if being.get("kind") not in {"mobile", "npc", "player"}:
                    continue
                if being.get("attackable") is False or being.get("consider_mark") in {"shopkeeper", "mota", "pet", "charmed"}:
                    continue
                identifier = being["being_id"]
                subject = names.reading(record.observation_id, identifier, being["name"])
                readings.append(subject)
                outlook = payload.get("fresh_considers", {}).get(identifier)
                fresh = identifier in visit.get("fresh", []) and outlook in {"safe", "even", "risky", "fatal"}
                pairs = [("instance-of", "Som-Mobile-Reading"), ("som-mobile-name", km_string(being["name"])), ("som-player", boolean(being["kind"] == "player")), ("som-fresh", boolean(fresh))]
                if fresh:
                    pairs.append(("som-outlook", token(outlook)))
                forms.append(now_has(subject, pairs))
            projection = goal_view_frame(self.player_name, "reading", record.observation_id)
            forms.append(now_has(projection, [("instance-of", "Som-Goal-View"), ("som-reading", seq(readings))]))
        if record.kind == "consider" and "beings" not in payload:
            missing.append("Consider evidence lacks its captured tactical context")
        return forms, missing
