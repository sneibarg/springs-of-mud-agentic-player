from dataclasses import asdict, dataclass
from uuid import uuid4

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class InferenceRequest:
    request_id: str
    kind: str
    session_id: str
    player_name: str
    evidence_revision: int = 0
    goal_revision: int = 0
    input_hash: str = ""
    goal_hash: str = ""
    synchronized_sequence: int = 0

    @classmethod
    def create(cls, kind: str = "level", **context) -> "InferenceRequest":
        return cls(request_id=uuid4().hex, kind=kind, session_id=context.pop("session_id", "isolated"), player_name=context.pop("player_name", "Isolated"), **context)

    def to_review(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "InferenceRequest":
        return cls(**SharedUtil.snake_tree(data))
