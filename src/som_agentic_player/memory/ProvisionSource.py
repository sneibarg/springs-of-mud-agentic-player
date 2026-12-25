from dataclasses import asdict, dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class ProvisionSource:
    """An attributed source, never proof of carried stock or current access."""

    source_id: str
    kind: str
    name: str
    room_id: str = ""
    shop_id: str = ""
    keeper_id: str = ""
    vessels: tuple[str, ...] | None = None
    means: str = ""
    vessel: str = ""
    source_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if self.kind not in {"shop", "food", "drink"} or any(not isinstance(value, str) for value in (self.source_id, self.name, self.room_id, self.shop_id, self.keeper_id, self.means, self.vessel)) or not self.source_id or not self.name.strip():
            raise ValueError("A provision source requires its identity, kind, and name")
        if any(not isinstance(values, tuple) or any(not isinstance(value, str) or not value.strip() for value in values) for values in ((self.vessels,) if self.vessels is not None else ()) + (self.source_ids,)):
            raise ValueError("Provision sequences must contain nonempty strings")

    def to_review(self):
        return asdict(self)

    @classmethod
    def from_json(cls, data):
        if not isinstance(data, dict):
            raise ValueError("A provision source must be an object")
        payload = SharedUtil.snake_tree(data)
        for key in ("vessels", "source_ids"):
            if payload.get(key) is not None and not isinstance(payload[key], (tuple, list)):
                raise ValueError("A provision source sequence must be a list")
            payload[key] = None if key == "vessels" and payload.get(key) is None else tuple(payload.get(key, ()))
        return cls(**payload)
