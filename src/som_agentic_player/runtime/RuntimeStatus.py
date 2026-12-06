from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeStatus:
    agent_name: str
    state: str = "created"
    mode: str = "idle"
    logged_on: bool = False
    error: str | None = None
    dropped_events: int = 0
    command_owner: str = "runtime"
