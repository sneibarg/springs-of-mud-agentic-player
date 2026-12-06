from collections.abc import Mapping
from dataclasses import dataclass, field

from som_agentic_player.runtime.ImmutableData import freeze_data, thaw_data


@dataclass(frozen=True)
class RuntimeOperationResult:
    request_id: int
    operation: str
    message: str
    data: Mapping = field(default_factory=dict)
    state: str = field(default="completed", init=False)

    def __post_init__(self):
        if type(self.request_id) is not int or self.request_id < 1 or not isinstance(self.operation, str) or not self.operation or not isinstance(self.message, str) or not isinstance(self.data, Mapping):
            raise ValueError("Operation results require a request ID, operation, message, and mapping data")
        object.__setattr__(self, "data", freeze_data(self.data))

    def to_json(self) -> dict:
        return {"request_id": self.request_id, "operation": self.operation, "state": self.state, "message": self.message, "data": thaw_data(self.data)}

    @classmethod
    def from_json(cls, data: dict) -> "RuntimeOperationResult":
        if data.get("state", "completed") != "completed":
            raise ValueError("Operation results describe completed work")
        return cls(data["request_id"], data["operation"], data["message"], data.get("data", {}))
