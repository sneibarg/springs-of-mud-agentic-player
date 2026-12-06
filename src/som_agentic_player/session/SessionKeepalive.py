import logging

from som_agentic_player.bootstrap.BootstrapExchange import BootstrapExchange


logger = logging.getLogger(__name__)


class SessionKeepalive:
    """Send Enter on the drive thread only at a completed command boundary."""

    def __init__(self, channel, observations, *, validate=None, interval_s: float = 30.0):
        self.channel = channel
        self.observations = observations
        self.validate = validate
        self.interval_s = interval_s

    def tick(self) -> bool:
        channel = self.channel
        session = self.observations.memory.session
        if channel.idle_s < self.interval_s or not getattr(channel.client, "connected", True) or not channel.last_prompt or not channel.saw_prompt or channel.exchange_pending or session.pending_action is not None or session.observation_lines:
            return False
        if self.validate is not None:
            self.validate()
        logger.info("Sending Enter to keep the bootstrap/handoff connection active after %.1fs without input.", channel.idle_s)
        lines = BootstrapExchange(channel, self.observations, validate=self.validate, origin="keepalive").exchange("")
        if any(line.strip() for line in lines):
            self.observations.receive(lines, "", origin="keepalive", prompt=channel.last_prompt)
        else:
            # A prompt-only heartbeat is provenance, not another KM fact.
            session.evidence.append("server_response", origin="keepalive", lines=lines, payload={"complete": True, "prompt": channel.last_prompt})
            session.last_prompt = channel.last_prompt
            self.observations.memory.checkpoint()
        return True
