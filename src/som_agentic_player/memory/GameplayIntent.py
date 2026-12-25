from dataclasses import asdict, dataclass, field

from som_agentic_player.memory.PlayOutcome import PlayOutcome
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class GameplayIntent:
    """Session-local objectives and feedback; conclusions never establish completion."""

    destination_id: str = ""
    wanted_item_ids: list[str] = field(default_factory=list)
    investigated: list[str] = field(default_factory=list)
    blocked_actions: list[str] = field(default_factory=list)
    gear_invalidated_at: int = 0
    reserve: int = 0
    outcome: PlayOutcome | None = None

    def action_key(self, room_id: str, command: str) -> str:
        return room_id + ":" + command

    def block(self, room_id: str, command: str) -> None:
        key = self.action_key(room_id, command)
        if key not in self.blocked_actions:
            self.blocked_actions.append(key)

    def complete_gear_recovery(self, owned_item_ids, equipped_item_ids) -> bool:
        wanted = set(self.wanted_item_ids)
        if not wanted or not wanted.issubset(owned_item_ids) or not wanted.issubset(equipped_item_ids):
            return False
        self.wanted_item_ids.clear()
        return True

    def to_review(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "GameplayIntent":
        payload = SharedUtil.snake_tree(data)
        outcome = payload.pop("outcome", None)
        intent = cls(**payload)
        if isinstance(outcome, dict):
            intent.outcome = PlayOutcome.from_json(outcome)
        return intent
