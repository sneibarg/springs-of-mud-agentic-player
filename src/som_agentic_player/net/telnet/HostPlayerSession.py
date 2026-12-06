from som_agentic_player.net.telnet.HostTransport import HostTransport


class HostPlayerSession:
    """A borrowed playing connection. Closing detaches; the host's policy owns socket closure."""

    def __init__(self, host, token, epoch: int):
        self.host = host
        self.token = token
        self.client = HostTransport(host, token, epoch)

    def close(self) -> None:
        self.host._detach(self.token)
