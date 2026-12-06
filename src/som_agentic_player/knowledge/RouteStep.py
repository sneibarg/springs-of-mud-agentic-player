from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class RouteStep:
    frame: str
    direction: str
    destination_frame: str | None = None
    requires_open: bool | None = None
    requires_unlock: bool | None = None

    @classmethod
    def from_json(cls, data: dict) -> "RouteStep":
        data = SharedUtil.snake_tree(data)
        return cls(**data)
