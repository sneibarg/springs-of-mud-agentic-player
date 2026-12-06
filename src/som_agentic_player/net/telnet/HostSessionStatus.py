from dataclasses import dataclass


@dataclass(frozen=True)
class HostSessionStatus:
    connected: bool
    owner: str
    attached: bool
    at_prompt: bool
    pending_lines: int
