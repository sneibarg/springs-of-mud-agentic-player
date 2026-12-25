from dataclasses import asdict, dataclass, field
import hashlib
import json
import re

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class ProvisionEntry:
    name: str
    count: int = 1
    aliases: list[str] | None = None
    kind: str = ""
    nonempty: bool | None = None
    liquid: str = ""
    slot: str = ""
    worn: bool = False


@dataclass
class ProvisionState:
    """Live needs, carried roots, one worn snapshot, and local fountain selectors."""

    hungry: bool | None = None
    thirsty: bool | None = None
    need_sources: dict[str, str] = field(default_factory=dict)
    inventory: list[ProvisionEntry] = field(default_factory=list)
    inventory_status: str = "unknown"
    equipped: list[ProvisionEntry] = field(default_factory=list)
    equipped_status: str = "unknown"
    fountains: list = field(default_factory=list)
    inventory_source: str = ""
    revision: int = 0
    attempts: dict[str, str] = field(default_factory=dict)
    reason: str = ""
    coins: int | None = None
    offers: list[dict] = field(default_factory=list)
    shop_room_id: str = ""
    shop_visit_id: str = ""
    shop_keeper_id: str = ""
    task: dict = field(default_factory=dict)
    assessed: dict[str, dict] = field(default_factory=dict)
    blocked: list[str] = field(default_factory=list)
    uses: dict[str, int] = field(default_factory=dict)
    requested_type: str = ""
    request_status: str = "idle"

    @property
    def searching(self):
        return self.request_status == "seeking"

    @property
    def needed(self):
        return self.hungry is True or self.thirsty is True or self.searching

    def request(self, kind):
        if kind not in {"food", "drink", "off"}:
            raise ValueError("Provision type must be food, drink, or off")
        self.requested_type = "" if kind == "off" else kind
        self.request_status = "idle" if kind == "off" else "seeking"
        self.reason = ""
        self.revision += 1
        if kind != "off":
            self.attempts.clear()
            self.blocked.clear()
            self.uses.clear()
            if self.inventory_status == "unreadable":
                self.inventory_status = "unknown"

    def complete_request(self):
        if self.searching:
            self.request_status = "complete"
            self.reason = f"Confirmed {self.requested_type} provisions are on hand."
            self.revision += 1

    def need(self, name, value, source):
        if name not in {"hungry", "thirsty"} or type(value) is not bool:
            raise ValueError("Invalid provision need")
        if getattr(self, name) is not value:
            setattr(self, name, value)
            self.revision += 1
            if value is False:
                self.blocked.clear()
                self.uses.clear()
        self.need_sources[name] = source

    def invalidate(self, *, money=True, retain_worn=False):
        if self.inventory_status != "unknown" or self.equipped_status != "unknown" or any(entry.nonempty is not None for entry in self.inventory):
            self.revision += 1
        self.inventory_status = "unknown"
        self.equipped_status = "unknown"
        self.equipped = []
        if retain_worn:
            self.assessed = {selector: item for selector, item in self.assessed.items() if item.get("kind") in {"vessel", "container"}}
        else:
            self.assessed.clear()
        self.offers.clear()
        self.shop_visit_id = ""
        for entry in self.inventory:
            entry.nonempty = None
        if money:
            self.coins = None

    def remember_fountain(self, room_id, selector, item_id, source_id):
        """Keep one local drink selector. This is not a transferable provision source."""
        if not isinstance(room_id, str) or not room_id or not isinstance(selector, str) or re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", selector) is None or not isinstance(item_id, str) or not isinstance(source_id, str):
            raise ValueError("A fountain selector needs a room and one command word")
        self.fountains = [row for row in self.fountains if not (row.get("room_id") == room_id and row.get("selector") == selector)]
        self.fountains.append({"room_id": room_id, "selector": selector, "item_id": item_id, "source_id": source_id})
        if len(self.fountains) > 32:
            del self.fountains[0]

    def context(self):
        return hashlib.sha256(json.dumps(self.to_review(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def attempt_key(self, room):
        return f"{self.revision}:{room.visit_id}:{self.inventory_source}"

    def tried(self, command, room):
        return self.attempts.get(command) == self.attempt_key(room)

    def sent(self, command, room):
        self.attempts[command] = self.attempt_key(room)
        if command.partition(" ")[0] in {"buy", "fill", "eat", "drink"}:
            self.uses[command] = self.uses.get(command, 0) + 1
        if len(self.attempts) > 128:
            del self.attempts[next(iter(self.attempts))]

    def selector(self, index):
        if self.inventory_status != "complete" or not 0 <= index < len(self.inventory):
            return ""
        target = self.inventory[index]
        if target.count != 1 or not target.aliases:
            return ""
        # Do not guess an ordinal across unknown aliases or combined groups.
        for word in target.aliases:
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", word):
                continue
            if all(entry.aliases is not None and not any(alias.casefold().startswith(word.casefold()) for alias in entry.aliases) for entry in self.inventory[:index]):
                return word.lower()
        return ""

    def resolve(self, selector):
        if self.inventory_status != "complete" or not re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", selector):
            return None
        for index, entry in enumerate(self.inventory):
            if entry.aliases is None:
                return None
            if any(alias.casefold().startswith(selector.casefold()) for alias in entry.aliases):
                return index if entry.count == 1 else None
        return None

    def to_review(self):
        return asdict(self)

    @classmethod
    def from_json(cls, data):
        payload = SharedUtil.snake_tree(data)
        entries = payload.pop("inventory", [])
        equipped = payload.pop("equipped", [])
        state = cls(**payload, inventory=[ProvisionEntry(**entry) for entry in entries], equipped=[ProvisionEntry(**entry) for entry in equipped])
        if state.requested_type not in {"", "food", "drink"} or state.request_status not in {"idle", "seeking", "complete"} or (state.request_status == "idle") != (state.requested_type == ""):
            raise ValueError("Invalid provision search request")
        if state.inventory_status not in {"unknown", "complete", "unreadable"} or state.equipped_status not in {"unknown", "complete", "unreadable", "unavailable"} or type(state.revision) is not int or state.revision < 0 or any(value is not None and type(value) is not bool for value in (state.hungry, state.thirsty)) or state.coins is not None and (type(state.coins) is not int or state.coins < 0):
            raise ValueError("Invalid provision state")
        for entry in state.inventory + state.equipped:
            if not isinstance(entry.name, str) or not entry.name or type(entry.count) is not int or entry.count < 1 or entry.kind not in {"", "food", "vessel", "container", "other"} or entry.nonempty is not None and type(entry.nonempty) is not bool or not isinstance(entry.slot, str) or type(entry.worn) is not bool or entry.aliases is not None and (not isinstance(entry.aliases, list) or not entry.aliases or any(not isinstance(alias, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", alias) for alias in entry.aliases)):
                raise ValueError("Invalid provision inventory entry")
        if any(not isinstance(value, dict) for value in (state.assessed, state.attempts, state.need_sources, state.task, state.uses)) or not isinstance(state.blocked, list) or any(not isinstance(command, str) for command in state.blocked) or not isinstance(state.fountains, list):
            raise ValueError("Invalid provision task state")
        if any(not isinstance(key, str) or not isinstance(value, str) for values in (state.attempts, state.need_sources) for key, value in values.items()) or any(not isinstance(key, str) or type(value) is not int or value < 0 for key, value in state.uses.items()):
            raise ValueError("Invalid provision attempt state")
        for selector, item in state.assessed.items():
            contents = item.get("contents")
            if not isinstance(selector, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", selector) or not isinstance(item, dict) or item.get("kind") not in {"food", "vessel", "container", "other"} or not isinstance(item.get("aliases"), list) or not item["aliases"] or any(not isinstance(alias, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", alias) for alias in item["aliases"]) or item.get("nonempty") is not None and type(item["nonempty"]) is not bool or item.get("closed") is not None and type(item.get("closed")) is not bool or contents is not None and (not isinstance(contents, list) or any(not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"] or type(row.get("count")) is not int or row["count"] < 1 for row in contents)):
                raise ValueError("Invalid provision item assessment")
        if any(not isinstance(row, dict) or not isinstance(row.get("room_id"), str) or not row["room_id"] or not re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", str(row.get("selector", ""))) or not isinstance(row.get("item_id"), str) or not isinstance(row.get("source_id"), str) for row in state.fountains):
            raise ValueError("Invalid fountain selector")
        if not isinstance(state.offers, list) or any(not isinstance(row, dict) or not isinstance(row.get("name"), str) or type(row.get("price")) is not int or row["price"] < 0 or type(row.get("level")) is not int or row["level"] < 0 for row in state.offers):
            raise ValueError("Invalid provision shop offerings")
        return state
