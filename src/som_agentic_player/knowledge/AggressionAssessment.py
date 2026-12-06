from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class AggressionAssessment:
    aggressive: tuple[str, ...] | None
    wandering: tuple[str, ...] | None
    route: tuple[str, ...] | None
    wanderers: tuple[str, ...] | None

    @classmethod
    def from_json(cls, data: dict) -> "AggressionAssessment":
        return cls(**{key: tuple(value) if value is not None else None for key, value in SharedUtil.snake_tree(data).items()})
