import math
from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class HandoffPolicy:
    interval_s: float = 30.0
    pending_limit: int = 32
    max_observations: int = 8
    max_expressions: int = 64
    time_budget_s: float = 2.0
    request_timeout_s: float = 1.0
    retry_delay_s: float = 5.0
    max_projection_records: int = 128

    def __post_init__(self) -> None:
        for value in (self.interval_s, self.time_budget_s, self.request_timeout_s, self.retry_delay_s):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError("Handoff durations must be finite and positive")
        for value in (self.pending_limit, self.max_observations, self.max_projection_records, self.max_expressions):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError("Handoff limits must be positive integers")

    @classmethod
    def from_json(cls, data: dict) -> "HandoffPolicy":
        return cls(**SharedUtil.snake_tree(data))
