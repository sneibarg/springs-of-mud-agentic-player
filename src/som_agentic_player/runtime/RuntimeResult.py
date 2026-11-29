from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeResult:
    exit_code: int
    error: str | None = None
    cleanup_errors: tuple[str, ...] = ()
