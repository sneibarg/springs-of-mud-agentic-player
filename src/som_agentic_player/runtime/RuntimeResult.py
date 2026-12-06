from collections.abc import Mapping
from dataclasses import dataclass, field

from som_agentic_player.runtime.ImmutableData import freeze_data, thaw_data


@dataclass(frozen=True)
class RuntimeResult:
    exit_code: int
    error: str | None = None
    cleanup_errors: tuple[str, ...] = ()
    persistence: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "persistence", freeze_data(self.persistence))

    def to_json(self) -> dict:
        return {"exit_code": self.exit_code, "error": self.error, "cleanup_errors": list(self.cleanup_errors), "persistence": thaw_data(self.persistence)}
