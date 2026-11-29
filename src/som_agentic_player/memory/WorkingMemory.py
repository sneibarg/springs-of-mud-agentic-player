from dataclasses import asdict
from uuid import uuid4
from collections import Counter

from som_agentic_player.memory.ConsiderOpponent import ConsiderOpponent, parse_consider
from som_agentic_player.memory.Conversation import Conversation
from som_agentic_player.memory.CommandList import CommandList
from som_agentic_player.memory.KnownCommand import KnownCommand
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.RoomExit import RoomExit
from som_agentic_player.memory.SessionBeing import SessionBeing
from som_agentic_player.memory.SessionItem import SessionItem
from som_agentic_player.memory.SessionRoom import SessionRoom
from som_agentic_player.util.SharedUtil import SharedUtil


_KINDS = {"player", "mobile", "npc"}


class WorkingMemory:
    """Session state and historical records for one player runtime.

    `command_knowledge` is the local description view, shared with the current
    WorldKnowledge during bootstrap/restoration. It never grants permission.
    Only `session` holds freshly observed command availability. Review output
    includes live state; runtime checkpoints preserve it and operator reviews display it.
    """

    def __init__(self):
        self.session = PlaySession()
        self.prior_sessions: list[PlaySession] = []
        self._beings: dict[str, SessionBeing] = {}
        self._rooms: dict[str, SessionRoom] = {}
        self._exits: dict[str, RoomExit] = {}
        self._items: dict[str, SessionItem] = {}
        self.command_knowledge = CommandList()
        self._considers: dict[str, ConsiderOpponent] = {}
        self._conversations: dict[tuple[str, str, str], Conversation] = {}
        self.checkpoint_callback = None

    def checkpoint(self) -> None:
        if self.checkpoint_callback is not None:
            self.checkpoint_callback()

    @classmethod
    def from_json(cls, data: dict) -> "WorkingMemory":
        """Restore the ID-preserving local review shape; callers decide freshness."""
        if not isinstance(data, dict):
            raise ValueError("Runtime memory must be an object")
        payload = SharedUtil.camel_to_snake_case(data)
        memory = cls()
        memory.session = PlaySession.from_json(payload["session"])
        memory.prior_sessions = [PlaySession.from_json(item) for item in payload.get("prior_sessions", [])]
        for section in ("players", "agentic_players", "mobiles", "npcs"):
            for row in payload.get(section, []):
                being = SessionBeing.from_json(row)
                if not being.being_id or being.being_id in memory._beings:
                    raise ValueError("Duplicate or empty checkpoint encounter identity")
                memory._beings[being.being_id] = being
        for row in payload.get("rooms", []):
            room = SessionRoom.from_json(row)
            if not room.room_id or room.room_id in memory._rooms:
                raise ValueError("Duplicate or empty checkpoint room identity")
            memory._rooms[room.room_id] = room
            for edge in room.exit_records:
                if edge.room_id != room.room_id or edge.exit_id in memory._exits:
                    raise ValueError("Invalid checkpoint exit ownership")
                memory._exits[edge.exit_id] = edge
            for item in room.items:
                if item.item_id in memory._items:
                    raise ValueError("Duplicate checkpoint item identity")
                memory._items[item.item_id] = item
        for section, factory, registry, identity in (("room_exits", RoomExit, memory._exits, "exit_id"), ("items", SessionItem, memory._items, "item_id")):
            for row in payload.get(section, []):
                value = factory.from_json(row)
                identifier = getattr(value, identity)
                if identifier in registry and registry[identifier] != value:
                    raise ValueError("Conflicting checkpoint identity snapshots")
                registry.setdefault(identifier, value)
        memory.command_knowledge = CommandList.from_json(payload.get("commands", []))
        for row in payload.get("considers", []):
            reading = ConsiderOpponent(**SharedUtil.snake_tree(row))
            memory._considers[reading.target.lower()] = reading
            if reading.subject:
                memory._considers[reading.subject.lower()] = reading
        for identifier, row in payload.get("encounter_considers", {}).items():
            if identifier not in memory._beings:
                raise ValueError("Checkpoint consider references an unknown encounter")
            reading = ConsiderOpponent(**SharedUtil.snake_tree(row))
            memory._considers["id:" + identifier] = next((existing for existing in memory._considers.values() if existing == reading), reading)
        for row in payload.get("conversations", []):
            value = Conversation.from_json(row)
            memory.remember_conversation(value.topic, value.location, value.location_name, participants=value.participants, interest=value.interest)
        return memory

    def clear(self) -> None:
        self.session = PlaySession()
        self.prior_sessions.clear()
        self._beings.clear()
        self._rooms.clear()
        self._exits.clear()
        self._items.clear()
        self.command_knowledge = CommandList()
        self._considers.clear()
        self._conversations.clear()

    def remember_player(self, name: str, *, agentic: bool | None = None, room_name: str = "", auras: list[str] | None = None, being_id: str | None = None, room_id: str = "") -> SessionBeing:
        being = self._upsert(name, "player", room_name, auras, being_id, room_id)
        if agentic is not None:
            being.agentic = agentic
        return being

    def remember_mobile(self, name: str, *, room_name: str = "", aggressive: bool | None = None, auras: list[str] | None = None, being_id: str | None = None, room_id: str = "") -> SessionBeing:
        being = self._upsert(name, "mobile", room_name, auras, being_id, room_id)
        if aggressive is not None:
            being.aggressive = aggressive
        return being

    def remember_npc(self, name: str, *, room_name: str = "", auras: list[str] | None = None, being_id: str | None = None, room_id: str = "") -> SessionBeing:
        return self._upsert(name, "npc", room_name, auras, being_id, room_id)

    def note_aggressive(self, name: str, *, room_name: str = "", being_id: str | None = None, room_id: str = "") -> SessionBeing:
        return self.remember_mobile(name, room_name=room_name, aggressive=True, being_id=being_id, room_id=room_id)

    def remember_room(self, name: str, *, description: str | None = None, exits: list[str] | None = None, items: list | None = None, room_id: str | None = None) -> SessionRoom:
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("A session room needs a name")
        if room_id is not None:
            room = self._rooms.get(room_id)
        else:
            matches = self.rooms_named(cleaned)
            if len(matches) > 1:
                raise ValueError("Room name is ambiguous; supply room_id")
            room = matches[0] if matches else None
        if room is None:
            room = SessionRoom(name=cleaned, room_id=room_id or "Room-" + uuid4().hex)
            self._rooms[room.room_id] = room
        room.update(cleaned, description, exits, _session_items(items) if items is not None else None)
        for item in room.items:
            item.room_id = room.room_id
        self._exits.update((entry.exit_id, entry) for entry in room.exit_records)
        self._items.update((item.item_id, item) for item in room.items)
        return room

    def room_by_id(self, room_id: str) -> SessionRoom | None:
        return self._rooms.get(room_id)

    def exit_by_id(self, exit_id: str) -> RoomExit | None:
        return self._exits.get(exit_id)

    def item_by_id(self, item_id: str) -> SessionItem | None:
        return self._items.get(item_id)

    def rooms_named(self, name: str) -> list[SessionRoom]:
        return [room for room in self._rooms.values() if room.name.lower() == name.strip().lower()]

    def room_named(self, name: str) -> SessionRoom | None:
        matches = self.rooms_named(name)
        return matches[0] if len(matches) == 1 else None

    def rooms(self) -> list[SessionRoom]:
        return sorted(self._rooms.values(), key=lambda room: room.name.lower())

    def current_beings(self) -> list[SessionBeing]:
        if not self.session.room.current:
            return []
        return [self._beings[key] for key in self.session.room.occupant_ids if key in self._beings]

    def resolve_current_being(self, target: str) -> SessionBeing | None:
        words = target.strip().lower().split()
        matches = [being for being in self.current_beings() if words and all(word in being.name.lower().split() for word in words)]
        return matches[0] if len(matches) == 1 else None

    def observe_room(self, name: str, *, description: str | None = None, exits: list[str] | None = None, beings: list[SessionBeing] | None = None, items: list | None = None, room_id: str | None = None, new_visit: bool = False, connect_from: str = "", direction: str = "", replace_presence: bool = True) -> SessionRoom:
        visit = self.session.room
        if room_id is None:
            same_visit = not new_visit and visit.room_id and visit.name.lower() == name.strip().lower()
            room_id = visit.room_id if same_visit else "Room-" + uuid4().hex
        previous = self.current_beings() if visit.room_id == room_id and not new_visit else []
        room = self.remember_room(name, description=description, exits=exits, room_id=room_id)
        visit.observe(room.name, room.exits, room_id=room.room_id, new_visit=new_visit)
        self.session.look_unread = False
        if beings is not None:
            old_counts = Counter((being.kind, being.name.lower()) for being in previous)
            new_counts = Counter((being.kind, being.name.lower()) for being in beings)
            occupants = [] if replace_presence else list(visit.occupant_ids)
            for incoming in beings:
                key = (incoming.kind, incoming.name.lower())
                prior = next((being for being in previous if (being.kind, being.name.lower()) == key), None)
                if incoming.provisional and old_counts[key] == new_counts[key] == 1:
                    being = prior
                    if being.auras != incoming.auras or incoming.aggressive is True:
                        visit.fresh.discard(being.being_id)
                    being.observe(incoming.name, incoming.kind, room.name, room.room_id, incoming.auras, incoming.aggressive, incoming.agentic)
                    incoming.being_id = being.being_id
                else:
                    being = incoming
                    being.room_id = room.room_id
                    being.room_name = room.name
                self._beings[being.being_id] = being
                if being.being_id not in occupants:
                    occupants.append(being.being_id)
            visit.occupant_ids = occupants
            if replace_presence:
                visit.fresh.intersection_update(occupants)
                self.session.combat.retain_present(set(occupants))
                visit.presence_complete = True
        if items is not None:
            incoming_items = _session_items(items)
            old_counts = Counter((item.line or item.name, item.source) for item in room.items)
            new_counts = Counter((item.line or item.name, item.source) for item in incoming_items)
            observation_index = 0
            for item in incoming_items:
                item.observation_index = observation_index if item.source == "object" else None
                observation_index += item.source == "object"
                key = (item.line or item.name, item.source)
                if old_counts[key] == new_counts[key] == 1:
                    previous_item = next(old for old in room.items if (old.line or old.name, old.source) == key)
                    item.item_id = previous_item.item_id
                    if item.selector_keywords is None and previous_item.selector_keywords is not None:
                        item.selector_keywords = list(previous_item.selector_keywords)
                    if previous_item.keyword_known and not item.keyword_known:
                        item.name = previous_item.name
                        item.keyword_known = True
            room.update(room.name, items=incoming_items)
            for item in room.items:
                item.room_id = room.room_id
            self._items.update((item.item_id, item) for item in room.items)
        if connect_from and direction:
            origin = self.room_by_id(connect_from)
            if origin is not None:
                for entry in origin.exit_records:
                    if entry.direction == direction:
                        entry.note_destination(room.room_id)
        return room

    def apply_room_items(self, room_id: str, revision: int, items: list) -> bool:
        visit = self.session.room
        room = self.room_by_id(room_id)
        if room is None or not visit.current or visit.room_id != room_id or visit.revision != revision:
            return False
        enriched = _session_items(items)
        raw_counts = Counter(item.line for item in room.items if item.source == "object")
        for line, count in raw_counts.items():
            offered = sum(item.line == line for item in enriched)
            if offered and (offered != count or count > 1):
                enriched = [item for item in enriched if item.line != line]
        for item in enriched:
            matching = [old for old in room.items if old.line and old.line == item.line]
            if len(matching) == 1 and sum(other.line == item.line for other in enriched) == 1:
                item.item_id = matching[0].item_id
                item.observation_index = matching[0].observation_index
                item.selector_keywords = list(matching[0].selector_keywords) if matching[0].selector_keywords is not None else None
                item.source = matching[0].source
        for line in raw_counts:
            if not any(item.line == line for item in enriched):
                enriched.extend(item for item in room.items if item.source == "object" and item.line == line)
        room.update(room.name, items=enriched)
        for item in room.items:
            item.room_id = room.room_id
        self._items.update((item.item_id, item) for item in room.items)
        visit.revision += 1
        return True

    def remember_command(self, name: str, *, category: str = "", help_text: str = "") -> KnownCommand:
        """Update cached descriptions. This never changes session availability."""
        return self.command_knowledge.remember(name, category=category, help_text=help_text)

    def observe_commands(self, names: list[str]) -> list[KnownCommand]:
        """Replace availability from a full server list, preserving description history."""
        observed = [KnownCommand(name) for name in names]
        ordered = CommandList()
        for command in observed:
            previous = self.command_knowledge.named(command.name)
            ordered.remember(command.name, category=previous.category if previous else "", help_text=previous.help_text if previous else "")
        self.command_knowledge.replace(ordered.merged_with(self.command_knowledge).records())
        self.session.observe_commands([command.name for command in observed])
        return [self.command_knowledge.named(command.name) for command in observed]

    def command_named(self, name: str) -> KnownCommand | None:
        return self.command_knowledge.named(name)

    def commands(self) -> list[KnownCommand]:
        """The legacy description view; use session.command_available for permission."""
        return self.command_knowledge.records()

    def replace_commands(self, commands: list[KnownCommand]) -> None:
        """Restore/replace descriptions only, without granting execution authority."""
        self.command_knowledge.replace(commands)

    def remember_conversation(self, topic: str, location: str, location_name: str, *, participants: list[str] | None = None, interest: int | None = None) -> Conversation:
        """Remember one conversation.

        The same topic, location, and location name stay one conversation. A
        later call with participants replaces that list. Omitting interest
        leaves the stored priority.
        """
        draft = Conversation(topic=topic, location=location, location_name=location_name, participants=[] if participants is None else participants, interest=0 if interest is None else interest)
        stored = self._conversations.get(_conversation_key(draft))
        if stored is None:
            self._conversations[_conversation_key(draft)] = draft
            return draft
        stored.topic = draft.topic
        stored.location_name = draft.location_name
        if participants is not None:
            stored.participants = draft.participants
        if interest is not None:
            stored.set_interest(interest)
        return stored

    def conversation_for(self, topic: str, location: str, location_name: str) -> Conversation | None:
        return self._conversations.get((topic.strip().lower(), location.strip().lower(), location_name.strip().lower()))

    def conversations(self) -> list[Conversation]:
        return sorted(self._conversations.values(), key=lambda conversation: (-conversation.interest, conversation.topic.lower(), conversation.location, conversation.location_name.lower()))

    def remember_consider(self, target: str, lines: list[str], *, kind: str, agentic: bool = False, being_id: str | None = None, create_subject: bool = True) -> ConsiderOpponent:
        if kind not in _KINDS:
            raise ValueError(f"Consider kind must be player, mobile, or npc, got {kind}")
        reading = parse_consider(target, lines, kind="agentic" if agentic and kind == "player" else kind)
        self._considers[reading.target.lower()] = reading
        if reading.subject and reading.subject.lower() != reading.target.lower():
            self._considers[reading.subject.lower()] = reading
        if being_id is not None:
            self._considers["id:" + being_id] = reading
        if reading.estimated and being_id is None and create_subject:
            if len(self.beings_named(reading.subject)) <= 1:
                self._remember_subject(reading, agentic=agentic)
        return reading

    def being_by_id(self, being_id: str) -> SessionBeing | None:
        return self._beings.get(being_id)

    def beings_named(self, name: str) -> list[SessionBeing]:
        return [being for being in self._beings.values() if being.name.lower() == name.strip().lower()]

    def being_named(self, name: str) -> SessionBeing | None:
        matches = self.beings_named(name)
        return matches[0] if len(matches) == 1 else None

    def consider_for_id(self, being_id: str) -> ConsiderOpponent | None:
        return self._considers.get("id:" + being_id)

    def consider_for(self, name: str) -> ConsiderOpponent | None:
        if len(self.beings_named(name)) > 1:
            return None
        return self._considers.get(name.strip().lower())

    def players(self) -> list[SessionBeing]:
        return [being for being in self._beings.values() if being.kind == "player" and not being.agentic]

    def agentic_players(self) -> list[SessionBeing]:
        return [being for being in self._beings.values() if being.kind == "player" and being.agentic]

    def mobiles(self) -> list[SessionBeing]:
        return [being for being in self._beings.values() if being.kind == "mobile"]

    def npcs(self) -> list[SessionBeing]:
        return [being for being in self._beings.values() if being.kind == "npc"]

    def aggressive_mobiles(self) -> list[SessionBeing]:
        return [being for being in self.mobiles() if being.aggressive]

    def considers(self) -> list[ConsiderOpponent]:
        seen: set[int] = set()
        readings: list[ConsiderOpponent] = []
        for reading in self._considers.values():
            if id(reading) in seen:
                continue
            seen.add(id(reading))
            readings.append(reading)
        return readings

    def to_review(self) -> dict:
        """A readable snapshot. This is not the world-knowledge document."""
        return {"session": self.session.to_review(), "prior_sessions": [session.to_review() for session in self.prior_sessions], "players": [asdict(being) for being in _by_name(self.players())], "agentic_players": [asdict(being) for being in _by_name(self.agentic_players())], "mobiles": [asdict(being) for being in _by_name(self.mobiles())], "npcs": [asdict(being) for being in _by_name(self.npcs())], "aggressive_mobiles": [asdict(being) for being in _by_name(self.aggressive_mobiles())], "rooms": [room.to_review() for room in self.rooms()], "room_exits": [asdict(entry) for entry in self._exits.values()], "encounter_considers": {key[3:]: asdict(reading) for key, reading in self._considers.items() if key.startswith("id:")}, "items": [asdict(item) for item in self._items.values()], "commands": [asdict(command) for command in self.commands()], "considers": [asdict(reading) for reading in _by_target(self.considers())], "conversations": [asdict(conversation) for conversation in self.conversations()]}


    def _remember_subject(self, reading: ConsiderOpponent, *, agentic: bool) -> None:
        if reading.kind == "agentic":
            self.remember_player(reading.subject, agentic=True)
        elif reading.kind == "player":
            self.remember_player(reading.subject, agentic=agentic)
        elif reading.kind == "mobile":
            self.remember_mobile(reading.subject)
        else:
            self.remember_npc(reading.subject)

    def _upsert(self, name: str, kind: str, room_name: str, auras: list[str] | None = None, being_id: str | None = None, room_id: str = "") -> SessionBeing:
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("A session being needs a name")
        if being_id is not None:
            being = self._beings.get(being_id)
        else:
            matches = self.beings_named(cleaned)
            if len(matches) > 1:
                raise ValueError("Being name is ambiguous; supply being_id")
            being = matches[0] if matches else None
        if being is None:
            being = SessionBeing(cleaned, kind, being_id=being_id or "Being-" + uuid4().hex)
            self._beings[being.being_id] = being
        being.observe(cleaned, kind, room_name, room_id, auras)
        return being


def _session_items(items) -> list[SessionItem]:
    """Keep distinct item sightings, including duplicate look keywords."""
    stored: list[SessionItem] = []
    if not isinstance(items, list):
        return stored
    for item in items:
        session_item = _session_item(item)
        if session_item is None:
            continue
        stored.append(session_item)
    return stored


def _session_item(item) -> SessionItem | None:
    if isinstance(item, SessionItem):
        name, line, source = item.name, item.line, item.source
    elif isinstance(item, dict):
        name, line, source = item.get("name", ""), item.get("line", ""), item.get("source", "")
    else:
        return None
    cleaned = str(name or "").strip().lower()
    if not cleaned:
        return None
    identifier = item.item_id if isinstance(item, SessionItem) else "Item-" + uuid4().hex
    keyword_known = item.keyword_known if isinstance(item, SessionItem) else bool(item.get("keyword_known", item.get("keywordKnown", True)))
    provisional = item.provisional if isinstance(item, SessionItem) else True
    room_id = item.room_id if isinstance(item, SessionItem) else ""
    return SessionItem(name=cleaned, line=str(line or "").strip(), source=str(source or "").strip().lower(), item_id=identifier, keyword_known=keyword_known, provisional=provisional, room_id=room_id, observation_index=item.observation_index if isinstance(item, SessionItem) else None, selector_keywords=list(item.selector_keywords) if isinstance(item, SessionItem) and item.selector_keywords is not None else None)


def _conversation_key(conversation: Conversation) -> tuple[str, str, str]:
    return conversation.topic.lower(), conversation.location, conversation.location_name.lower()


def _by_name(beings: list[SessionBeing]) -> list[SessionBeing]:
    return sorted(beings, key=lambda being: being.name.lower())


def _by_target(readings: list[ConsiderOpponent]) -> list[ConsiderOpponent]:
    return sorted(readings, key=lambda reading: reading.target.lower())
