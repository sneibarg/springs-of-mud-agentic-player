from dataclasses import asdict, dataclass, field, replace
import hashlib
import json
from types import MappingProxyType
from typing import Any

from som_agentic_player.memory.CommandList import CommandList
from som_agentic_player.memory.KnownCommand import KnownCommand
from som_agentic_player.knowledge.KnowledgeResult import KnowledgeResult
from som_agentic_player.knowledge.PlayerSituation import PlayerSituation
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class HelpArticle:
    """One topic the help prompt extracted from a help page."""

    keyword: str
    text: str


@dataclass
class HelpTopic:
    command: str
    keyword: str
    text: str
    raw: str
    missing: bool = False
    topics: list[HelpArticle] = field(default_factory=list)


@dataclass
class AreaRecord:
    name: str
    author: str = ""
    level_range: str = ""


@dataclass
class PlayerRecord:
    name: str
    level: int
    race: str
    character_class: str
    title: str = ""
    agentic: bool = False
    self_character: bool = False
    room_name: str = ""
    flags: str = ""
    auras: list[str] = field(default_factory=list)


@dataclass
class BeingRecord:
    name: str
    kind: str
    pose: str
    room_name: str
    detail: str = ""
    auras: list[str] = field(default_factory=list)


@dataclass
class RoomItem:
    """One named item from a room look, with the line it came from and its source."""

    name: str
    line: str = ""
    source: str = ""


@dataclass
class RoomSnapshot:
    name: str = ""
    description: str = ""
    exits: list[str] = field(default_factory=list)
    item_lines: list[str] = field(default_factory=list)
    items: list[RoomItem] = field(default_factory=list)


def _key(value: str) -> str:
    return value.strip().lower()


class WorldKnowledge:
    """Local server knowledge and session-bound, revision-checked KM views."""

    def __init__(self):
        self.login_lines: list[str] = []
        self.help_topics: dict[str, HelpTopic] = {}
        self.areas: dict[str, AreaRecord] = {}
        self.mobiles: dict[str, BeingRecord] = {}
        self.npcs: dict[str, BeingRecord] = {}
        self.players: dict[str, PlayerRecord] = {}
        self.room: RoomSnapshot | None = None
        self.commands = CommandList()
        self._revision = 0
        self._snapshot_hash = ""
        self.query_revision = 0
        self._conclusions: dict[str, KnowledgeResult] = {}
        self._queries = None
        self.situation: PlayerSituation | None = None
        self._situation_context = None

    @property
    def revision(self) -> int:
        snapshot = {"local": self.to_checkpoint(), "situation": asdict(self.situation) if self.situation is not None else None}
        digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()
        if digest != self._snapshot_hash:
            self._snapshot_hash = digest
            self._revision += 1
            self._invalidate_results("Local knowledge changed")
        return self._revision

    @property
    def conclusions(self):
        self.revision
        if self._queries is not None:
            for key, result in tuple(self._conclusions.items()):
                if result.request is not None and result.status not in {"stale", "failed", "invalid", "unavailable", "pending"} and not self._queries.current(result):
                    self._conclusions[key] = replace(result, status="stale", reason="Query context changed")
        return MappingProxyType(dict(self._conclusions))

    def _invalidate_results(self, reason: str) -> None:
        self._conclusions = {key: replace(result, status="stale", reason=reason) for key, result in self._conclusions.items()}

    def invalidate(self, reason: str = "Knowledge invalidated") -> None:
        self.revision
        self._revision += 1
        self._invalidate_results(reason)

    def apply_checkpoint(self, document: dict) -> None:
        """Apply a local KM-era checkpoint without granting live availability."""
        snapshot = WorldKnowledge.from_checkpoint(document)
        for name in ("login_lines", "help_topics", "areas", "mobiles", "npcs", "players", "room"):
            setattr(self, name, getattr(snapshot, name))
        self.commands.replace(snapshot.command_records())
        self.situation = None
        self._situation_context = None
        self.invalidate("Bootstrap knowledge replaced")

    @property
    def assertions(self) -> tuple:
        return self.situation.assertions if self.situation is not None else ()

    @property
    def situation_frames(self):
        return MappingProxyType({frame.reference: frame for frame in self.situation.frames}) if self.situation is not None else MappingProxyType({})

    def apply_situation(self, situation: PlayerSituation) -> None:
        """Atomically load remote assertions as descriptions, never as live observations."""
        from som_agentic_player.knowledge.SituationKnowledge import SituationKnowledge

        commands, topics, areas = SituationKnowledge(situation).descriptions()
        self.situation = situation
        self.commands.replace(commands)
        self.help_topics = {_key(topic.command): topic for topic in topics}
        self.areas = {_key(area.name): area for area in areas}
        self.invalidate("Player situation loaded")

    def bind_queries(self, memory, player, handoff=None, *, inputs=None) -> None:
        from som_agentic_player.knowledge.KnowledgeQueries import KnowledgeQueries
        self.invalidate("Knowledge query binding changed")
        self._queries = KnowledgeQueries(self, memory, player, handoff, inputs or (lambda: {}))

    def is_current(self, result: KnowledgeResult) -> bool:
        return self._queries is not None and self._queries.current(result)

    def to_review(self) -> dict:
        return {"revision": self.revision, "query_revision": self.query_revision, "local_snapshot": self.to_checkpoint(), "situation": asdict(self.situation) if self.situation is not None else None, "conclusions": [asdict(result) for result in self.conclusions.values()]}

    def _query(self, kind: str, method: str, *args, **kwargs):
        if self._queries is None:
            return KnowledgeResult(kind, "unavailable", None, None, self.revision, self.query_revision, "", reason="No bound knowledge query context")
        return getattr(self._queries, method)(*args, **kwargs)

    def read_commands(self, *, refresh=False) -> KnowledgeResult:
        return self._query("commands", "commands", refresh=refresh)

    def provision_supply(self, *, refresh=False) -> KnowledgeResult:
        return self._query("provisions", "provisions", refresh=refresh)

    def choose_area(self, level: int, *, refresh=False) -> KnowledgeResult:
        return self._query("area", "area", level, refresh=refresh)

    def route(self, origin_room_id: str, destination_room_id: str, *, refresh=False) -> KnowledgeResult:
        return self._query("route", "route", origin_room_id, destination_room_id, refresh=refresh)

    def aggression(self, origin_room_id: str, destination_room_id: str, *, refresh=False) -> KnowledgeResult:
        return self._query("aggression", "aggression", origin_room_id, destination_room_id, refresh=refresh)

    def mobile_destination(self, origin_room_id: str, goal, *, refresh=False) -> KnowledgeResult:
        return self._query("mobile", "mobile", origin_room_id, goal, refresh=refresh)

    def gear_recovery(self, wanted_item_ids, **options) -> KnowledgeResult:
        return self._query("gear", "gear", wanted_item_ids, **options)

    def remember_help(self, topic: HelpTopic) -> None:
        self.help_topics[_key(topic.command)] = topic

    def remember_area(self, area: AreaRecord) -> None:
        self.areas[_key(area.name)] = area

    def remember_player(self, player: PlayerRecord) -> None:
        self.players[_key(player.name)] = player

    def remember_mobile(self, being: BeingRecord) -> None:
        self.mobiles[self._being_key(being)] = being

    def remember_npc(self, being: BeingRecord) -> None:
        self.npcs[self._being_key(being)] = being

    def classify_being(self, name: str, room_name: str, attackable: bool | None) -> None:
        if attackable is None:
            return
        key = f"{_key(room_name)}|{_key(name)}"
        record = self.mobiles.get(key) or self.npcs.get(key)
        if record is None:
            return
        self.mobiles.pop(key, None)
        self.npcs.pop(key, None)
        kind = "mobile" if attackable else "npc"
        (self.mobiles if attackable else self.npcs)[key] = replace(record, kind=kind)

    def remember_command(self, name: str, *, category: str = "", help_text: str = "") -> KnownCommand:
        """Learn a description; availability is observed separately on the session."""
        return self.commands.remember(name, category=category, help_text=help_text)

    def replace_commands(self, commands: list[KnownCommand]) -> None:
        self.commands.replace(commands)

    def command_records(self) -> list[KnownCommand]:
        """Explicit learned rows in their stored order. Help never synthesizes verbs."""
        return self.commands.records()


    def has_commands(self) -> bool:
        """Whether checkpoint descriptions can skip help bootstrap, not execution permission."""
        return bool(self.command_records())

    @staticmethod
    def summary(knowledge: "WorldKnowledge") -> str:
        """Count every stored section, including the items in the current room."""
        room = knowledge.room
        items = len(room.item_lines) if room is not None else 0
        room_name = room.name.strip() if room is not None and room.name else ""
        topics = sum(len(topic.topics) for topic in knowledge.help_topics.values())
        categorized = sum(1 for command in knowledge.command_records() if str(command.category or "").strip())
        text = f"Knowledge: {len(knowledge.help_topics)} help, {topics} topics, {len(knowledge.command_records())} commands, {categorized} categorized, {len(knowledge.areas)} areas, {len(knowledge.mobiles)} mobiles, {len(knowledge.npcs)} npcs, {len(knowledge.players)} players, {items} items."
        if room_name:
            return f"{text}\nCurrent room: {room_name}"
        return text

    def help_for(self, command: str) -> HelpTopic | None:
        return self.help_topics.get(_key(command))

    def area_named(self, name: str) -> AreaRecord | None:
        return self.areas.get(_key(name))

    def player_named(self, name: str) -> PlayerRecord | None:
        return self.players.get(_key(name))

    def note_player_seen(self, name: str, room_name: str) -> None:
        player = self._match_player(name)
        if player is not None and room_name:
            player.room_name = room_name

    def _match_player(self, display_name: str) -> PlayerRecord | None:
        target = _key(display_name)
        first = target.split()[0] if target else ""
        for player in self.players.values():
            player_name = _key(player.name)
            if player_name == target or player_name == first:
                return player
        return None

    @staticmethod
    def _being_key(being: BeingRecord) -> str:
        return f"{_key(being.room_name)}|{_key(being.name)}"

    def to_checkpoint(self) -> dict[str, Any]:
        """Local checkpoint data; never sent to a snapshot service."""
        room = None
        if self.room is not None:
            room = {"name": self.room.name, "description": self.room.description, "exits": list(self.room.exits), "itemLines": list(self.room.item_lines), "items": [{"name": item.name, "line": item.line, "source": item.source} for item in self.room.items]}
        commands = [{"name": command.name, "category": command.category, "helpText": command.help_text} for command in self.command_records()]
        return {"loginLines": list(self.login_lines), "helpTopics": [{"command": topic.command, "keyword": topic.keyword, "text": topic.text, "raw": topic.raw, "missing": topic.missing, "topics": [{"keyword": article.keyword, "text": article.text} for article in topic.topics]} for topic in _sorted_values(self.help_topics)], "commands": commands, "areas": [{"name": area.name, "author": area.author, "levelRange": area.level_range} for area in _sorted_values(self.areas)], "mobiles": [_being_document(being) for being in _sorted_beings(self.mobiles)], "npcs": [_being_document(being) for being in _sorted_beings(self.npcs)], "players": [_player_document(player) for player in _sorted_values(self.players)], "room": room}

    @classmethod
    def from_checkpoint(cls, document: dict[str, Any]) -> "WorldKnowledge":
        payload = SharedUtil.snake_tree(document or {})
        knowledge = cls()
        knowledge.login_lines = [str(line) for line in payload.get("login_lines") or []]
        for item in payload.get("help_topics") or []:
            if isinstance(item, dict):
                knowledge.remember_help(HelpTopic(command=str(item.get("command", "")), keyword=str(item.get("keyword", "")), text=str(item.get("text", "")), raw=str(item.get("raw", "")), missing=bool(item.get("missing", False)), topics=[HelpArticle(keyword=str(article.get("keyword", "")), text=str(article.get("text", ""))) for article in item.get("topics") or [] if isinstance(article, dict)]))
        knowledge.commands = CommandList.from_json([item for item in payload.get("commands") or [] if isinstance(item, dict) and str(item.get("name", "")).strip()])
        for item in payload.get("areas") or []:
            if isinstance(item, dict) and str(item.get("name", "")).strip():
                knowledge.remember_area(AreaRecord(name=str(item.get("name", "")), author=str(item.get("author", "") or ""), level_range=str(item.get("level_range", "") or "")))
        for item in payload.get("mobiles") or []:
            being = _being_from(item, "mobile")
            if being is not None:
                knowledge.remember_mobile(being)
        for item in payload.get("npcs") or []:
            being = _being_from(item, "npc")
            if being is not None:
                knowledge.remember_npc(being)
        for item in payload.get("players") or []:
            player = _player_from(item)
            if player is not None:
                knowledge.remember_player(player)
        room = payload.get("room")
        if isinstance(room, dict):
            knowledge.room = RoomSnapshot(name=str(room.get("name", "") or ""), description=str(room.get("description", "") or ""), exits=[str(exit_name) for exit_name in room.get("exits") or []], item_lines=[str(line) for line in room.get("item_lines") or []], items=[RoomItem(name=str(item.get("name", "") or ""), line=str(item.get("line", "") or ""), source=str(item.get("source", "") or "")) for item in room.get("items") or [] if isinstance(item, dict) and str(item.get("name", "") or "").strip()])
        return knowledge


def _sorted_values(records: dict):
    return [records[key] for key in sorted(records)]


def _sorted_beings(records: dict[str, BeingRecord]) -> list[BeingRecord]:
    return sorted(records.values(), key=lambda being: (_key(being.room_name), _key(being.name)))


def _being_document(being: BeingRecord) -> dict[str, Any]:
    return {"name": being.name, "kind": being.kind, "pose": being.pose, "roomName": being.room_name, "detail": being.detail, "auras": list(being.auras)}


def _player_document(player: PlayerRecord) -> dict[str, Any]:
    return {"name": player.name, "level": player.level, "race": player.race, "characterClass": player.character_class, "title": player.title, "agentic": player.agentic, "selfCharacter": player.self_character, "roomName": player.room_name, "flags": player.flags, "auras": list(player.auras)}


def _being_from(item: Any, default_kind: str) -> BeingRecord | None:
    if not isinstance(item, dict) or not str(item.get("name", "")).strip():
        return None
    return BeingRecord(name=str(item.get("name", "")), kind=str(item.get("kind", default_kind) or default_kind), pose=str(item.get("pose", "") or ""), room_name=str(item.get("room_name", "") or ""), detail=str(item.get("detail", "") or ""), auras=_names(item.get("auras")))


def _player_from(item: Any) -> PlayerRecord | None:
    if not isinstance(item, dict) or not str(item.get("name", "")).strip():
        return None
    return PlayerRecord(name=str(item.get("name", "")), level=int(item.get("level", 0) or 0), race=str(item.get("race", "") or ""), character_class=str(item.get("character_class", "") or ""), title=str(item.get("title", "") or ""), agentic=bool(item.get("agentic", False)), self_character=bool(item.get("self_character", False)), room_name=str(item.get("room_name", "") or ""), flags=str(item.get("flags", "") or ""), auras=_names(item.get("auras")))


def _names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]
