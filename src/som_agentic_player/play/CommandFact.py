from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class CommandFact:
    frame: str
    name: str
    category: str | None = None
    help_text: str | None = None
    allowed: bool | None = None

    @classmethod
    def from_json(cls, data: dict) -> "CommandFact":
        data = SharedUtil.snake_tree(data)
        return cls(**data)
