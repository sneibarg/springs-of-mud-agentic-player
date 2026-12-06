class HostSessionError(RuntimeError):
    """Host connection or command authority is no longer valid."""


class HostSessionBusy(HostSessionError):
    """A control handoff must wait for a clean exchange boundary."""
