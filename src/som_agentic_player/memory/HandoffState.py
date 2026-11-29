from dataclasses import dataclass, field

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class HandoffState:
    player_name: str = ""
    plan_hashes: dict[str, str] = field(default_factory=dict)
    next_expression: dict[str, int] = field(default_factory=dict)
    blocked: dict[str, str] = field(default_factory=dict)
    accepted_through: int = 0
    last_error: str = ""

    def to_review(self) -> dict:
        return {"player_name": self.player_name, "plan_hashes": dict(self.plan_hashes), "next_expression": dict(self.next_expression), "blocked": dict(self.blocked), "accepted_through": self.accepted_through, "last_error": self.last_error}

    @classmethod
    def from_json(cls, data: dict) -> "HandoffState":
        return cls(**SharedUtil.camel_to_snake_case(data))
