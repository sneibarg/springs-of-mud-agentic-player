from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeEvent:
    sequence: int
    kind: str
    message: str
