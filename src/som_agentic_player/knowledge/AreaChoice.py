from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class AreaChoice:
    frame: str
    name: str | None = None
    level_low: int | None = None
    level_high: int | None = None

    @classmethod
    def from_json(cls, data: dict) -> "AreaChoice":
        data = SharedUtil.snake_tree(data)
        return cls(**data)
