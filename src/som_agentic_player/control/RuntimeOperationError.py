class RuntimeOperationError(RuntimeError):
    """A machine-readable failure of one operation, independent of runtime termination."""

    def __init__(self, code: str, message: str, *, operation: str = "", request_id: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.operation = operation
        self.request_id = request_id
        self.retryable = retryable
