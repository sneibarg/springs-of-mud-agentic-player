from dataclasses import asdict, dataclass, field

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class KmSaveState:
    status: str = "never"
    last_error: str = ""
    saved_at: str = ""
    file: str = ""
    receipt_hash: str = ""
    accepted_through: int = 0
    accepted_ids: list[str] = field(default_factory=list)

    def to_review(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "KmSaveState":
        return cls(**SharedUtil.snake_tree(data))
