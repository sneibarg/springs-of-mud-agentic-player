import logging
import threading


_lock = threading.Lock()


def enable_console_logging() -> None:
    """Expose bootstrap diagnostics when an embedded host has no INFO console sink."""
    with _lock:
        runtime = logging.getLogger("som_agentic_player")
        if runtime.getEffectiveLevel() > logging.INFO:
            runtime.setLevel(logging.INFO)
        current = runtime
        while current is not None:
            if any(isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler) and handler.level <= logging.INFO for handler in current.handlers):
                return
            current = current.parent if current.propagate else None
        handler = logging.StreamHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        handler.addFilter(lambda record: not _has_other_console_handler(runtime, handler, record.levelno))
        runtime.addHandler(handler)


def _has_other_console_handler(runtime, fallback, level: int) -> bool:
    current = runtime
    while current is not None:
        if any(handler is not fallback and isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler) and handler.level <= level for handler in current.handlers):
            return True
        current = current.parent if current.propagate else None
    return False
