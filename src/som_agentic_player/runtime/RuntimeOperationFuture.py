from concurrent.futures import Future


class RuntimeOperationFuture(Future):
    """A future whose request identity and queue acceptance remain available to hosts."""

    def __init__(self, request_id: int, operation: str):
        super().__init__()
        self._request_id = request_id
        self._operation = operation
        self._accepted = False

    @property
    def request_id(self) -> int:
        return self._request_id

    @property
    def operation(self) -> str:
        return self._operation

    @property
    def accepted(self) -> bool:
        return self._accepted

    def _accept(self) -> None:
        self._accepted = True
