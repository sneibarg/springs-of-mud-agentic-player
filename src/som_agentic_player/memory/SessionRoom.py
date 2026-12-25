from dataclasses import asdict, dataclass, field
import re
from uuid import uuid4

from som_agentic_player.memory.RoomExit import RoomExit
from som_agentic_player.memory.SessionItem import SessionItem
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class SessionRoom:
    name: str
    description: str = ""
    items: list[SessionItem] = field(default_factory=list)
    room_id: str = field(default_factory=lambda: "Room-" + uuid4().hex)
    provisional: bool = True
    exit_records: list[RoomExit] = field(default_factory=list)
    safe_room: bool | None = None
    repop_room: bool = False

    @property
    def exits(self) -> list[str]:
        return [entry.direction for entry in self.exit_records]

    def update(self, name: str, description: str | None = None, exits: list[str] | None = None, items: list[SessionItem] | None = None) -> None:
        self.name = name
        if description is not None:
            self.description = description
        if exits is not None:
            previous = {entry.direction: entry for entry in self.exit_records}
            directions = list(dict.fromkeys(direction.strip().lower() for direction in exits if direction.strip()))
            for entry in self.exit_records:
                entry.active = entry.direction in directions
            self.exit_records = [previous[direction] if direction in previous else RoomExit(direction, self.room_id) for direction in directions]
        if items is not None:
            self.items = list(items)

    def to_review(self) -> dict:
        return {"name": self.name, "description": self.description, "exits": self.exits, "items": [asdict(item) for item in self.items], "room_id": self.room_id, "provisional": self.provisional, "exit_records": [asdict(entry) for entry in self.exit_records], "safe_room": self.safe_room, "repop_room": self.repop_room}

    def note_kill(self) -> None:
        """The engine has seen a mobile or NPC die in this room."""
        self.repop_room = True

    def observe_safety(self, safe: bool) -> None:
        if not isinstance(safe, bool):
            raise ValueError("Room safety must be an observed boolean")
        self.safe_room = safe

    def item_selector(self, item_id: str, keyword: str) -> str:
        """Resolve one observed object ID to its visible ROM-style ordinal selector."""
        if not isinstance(keyword, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", keyword):
            return ""
        targets = [item for item in self.items if item.item_id == item_id]
        if len(targets) != 1 or targets[0].observation_index is None or targets[0].matches_keyword(keyword) is not True:
            return ""
        observed = sorted((item for item in self.items if item.observation_index is not None), key=lambda item: item.observation_index)
        if [item.observation_index for item in observed] != list(range(len(observed))):
            return ""
        ordinal = 0
        for item in observed:
            matches = item.matches_keyword(keyword)
            if matches is None:
                return ""
            ordinal += matches
            if item is targets[0]:
                return f"{ordinal}.{keyword.lower()}"
        return ""


    @classmethod
    def from_json(cls, data: dict) -> "SessionRoom":
        payload = SharedUtil.snake_tree(data)
        items = [SessionItem.from_json(item) for item in payload.pop("items", [])]
        records = payload.pop("exit_records", None)
        exits = payload.pop("exits", None)
        room = cls(**payload, items=items)
        if records is not None:
            room.exit_records = [RoomExit.from_json(entry) for entry in records]
        else:
            room.update(room.name, exits=exits)
        return room
