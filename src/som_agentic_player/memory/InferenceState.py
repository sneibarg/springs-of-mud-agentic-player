from dataclasses import dataclass

from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class InferenceState:
    evidence_revision: int = 0
    goal_revision: int = 0
    input_hash: str = ""
    goal_hash: str = ""
    active_request: InferenceRequest | None = None
    status: str = "idle"
    error: str = ""

    def observe(self, input_hash: str, goal_hash: str) -> None:
        if self.input_hash != input_hash:
            self.evidence_revision += 1
            self.input_hash = input_hash
        if self.goal_hash != goal_hash:
            self.goal_revision += 1
            self.goal_hash = goal_hash

    def to_review(self) -> dict:
        return {"evidence_revision": self.evidence_revision, "goal_revision": self.goal_revision, "input_hash": self.input_hash, "goal_hash": self.goal_hash, "active_request": self.active_request.to_review() if self.active_request is not None else None, "status": self.status, "error": self.error}

    @classmethod
    def from_json(cls, data: dict) -> "InferenceState":
        payload = SharedUtil.snake_tree(data)
        request = payload.pop("active_request", None)
        return cls(**payload, active_request=InferenceRequest.from_json(request) if request is not None else None)
