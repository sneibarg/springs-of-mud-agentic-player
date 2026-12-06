class HostTransport:
    """One runtime lease's CommandChannel client; stale leases never regain authority."""

    def __init__(self, host, token, epoch: int):
        self._host = host
        self._token = token
        self._epoch = epoch

    @property
    def connected(self) -> bool:
        return self._host._authorized(self._token, self._epoch)

    def send_line(self, line: str) -> None:
        self._host._send(line, token=self._token, epoch=self._epoch)

    def poll_line(self) -> str | None:
        return self._host._poll(self._token, self._epoch)
