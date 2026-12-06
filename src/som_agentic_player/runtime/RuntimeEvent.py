from collections.abc import Mapping
from dataclasses import dataclass, field

from som_agentic_player.runtime.ImmutableData import freeze_data, thaw_data


@dataclass(frozen=True)
class RuntimeEvent:
    sequence: int
    kind: str
    message: str
    request_id: int | None = None
    operation: str | None = None
    code: str | None = None
    data: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "data", freeze_data(self.data))

    def to_json(self) -> dict:
        return {"sequence": self.sequence, "kind": self.kind, "message": self.message, "request_id": self.request_id, "operation": self.operation, "code": self.code, "data": thaw_data(self.data)}

    @classmethod
    def from_json(cls, data: dict) -> "RuntimeEvent":
        return cls(data["sequence"], data["kind"], data["message"], data.get("request_id"), data.get("operation"), data.get("code"), data.get("data", {}))
