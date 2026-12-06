import logging
import time

from som_agentic_player.session.KmPersistence import KmPersistence
from som_agentic_player.channel.PlayError import PlayError

logger = logging.getLogger(__name__)


class RuntimePersistence:
    """Drive-thread checkpoints; storage errors cannot authorize another action."""

    def __init__(self, store, agent, memory, *, knowledge=None, clock=None):
        self.store = store
        self.agent = agent
        self.memory = memory
        self.knowledge = knowledge
        self.clock = clock or time.monotonic
        self.next_due = 0.0
        self.exporter = None
        self.write_sequence = 0
        self.last_error = None
        memory.checkpoint_callback = self.write

    def attach(self, engine):
        self.knowledge = engine.knowledge
        if engine.player is not None:
            self.exporter = KmPersistence(self.memory, engine.player, validate=engine.handoff.guard, clock=self.clock)
        self.write()

    def write(self):
        if self.memory.session.evidence.records and self.memory.session.identity is None:
            return
        try:
            self.store.save(self.agent, self.memory, self.knowledge)
        except (OSError, ValueError, TypeError) as exc:
            self.last_error = exc.__class__.__name__
            logger.error("Runtime checkpoint was not written: %s", exc.__class__.__name__)
            raise PlayError("Runtime checkpoint was not written; pending state remains in memory") from exc
        self.write_sequence += 1
        self.last_error = None
        self.next_due = self.clock() + 30.0

    def maintain(self, *, reason="periodic"):
        exported = self.exporter.tick(reason=reason) if self.exporter is not None else False
        if exported or reason != "periodic" or self.clock() >= self.next_due:
            self.write()
