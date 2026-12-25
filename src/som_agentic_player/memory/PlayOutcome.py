from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


_KINDS = {"hold", "yield", "blocked", "goal"}


@dataclass(frozen=True)
class PlayOutcome:
    """Why the latest step sent no command, kept for the next decision."""

    kind: str
    reason: str
    goal: str
    evidence: str
    reconsideration: str

    def __post_init__(self) -> None:
        if self.kind not in _KINDS or any(not isinstance(value, str) for value in (self.reason, self.goal, self.evidence, self.reconsideration)):
            raise ValueError("Play outcome requires a known kind and string details")

    @classmethod
    def from_json(cls, data: dict) -> "PlayOutcome":
        return cls(**SharedUtil.snake_tree(data))
