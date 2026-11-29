from dataclasses import dataclass
from som_agentic_player.util.SharedUtil import SharedUtil



@dataclass(frozen=True)
class LevelAttempt:
    """One command the licensed directive offers, in the order KM printed it."""

    role: str
    category: str
    verb: str
    argument: str

    def command(self) -> str:
        argument = self.argument
        if not argument:
            return self.verb
        return f"{self.verb} {argument}"

    @classmethod
    def from_json(cls, data: dict) -> "LevelAttempt":
        return cls(**SharedUtil.snake_tree(data))
