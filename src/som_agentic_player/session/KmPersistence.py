import hashlib
import json
import logging
import time
from datetime import datetime, timezone

from som_agentic_player.net.rest.KmClient import KmError

logger = logging.getLogger(__name__)


class KmPersistence:
    """Export status is independent of assertion acceptance and local checkpoint success."""

    def __init__(self, memory, player, *, validate, clock=None):
        self.memory = memory
        self.session = memory.session
        self.player = player
        self.validate = validate
        self.clock = clock or time.monotonic
        self.next_due = 0.0
        self.retry_at = 0.0

    def tick(self, *, reason="periodic") -> bool:
        state = self.session.km_save
        now = self.clock()
        if now < self.retry_at or (reason == "periodic" and now < self.next_due):
            return False
        sessions = self.memory.prior_sessions + [self.session]
        receipts = [(session.evidence.stream_id, sorted(session.evidence.accepted_ids), session.handoff.next_expression) for session in sessions]
        digest = hashlib.sha256(json.dumps(receipts, sort_keys=True).encode("utf-8")).hexdigest()
        accepted_ids = sorted({identifier for session in sessions for identifier in session.evidence.accepted_ids})
        accepted_through = self.session.handoff.accepted_through
        if reason == "periodic" and state.status == "saved" and state.receipt_hash == digest:
            return False
        try:
            self.validate()
            if self.memory.session is not self.session:
                raise KmError("KM export no longer owns the active session")
            result = self.player.save(timeout_s=1.0)
            self.validate()
            if self.memory.session is not self.session or result.ok is not True or result.player != "*" + self.player.name or not result.file:
                raise KmError("KM export result does not match the active session")
        except (KmError, LookupError, ValueError) as exc:
            state.status = "failed"
            state.last_error = str(exc)
            self.retry_at = now + 5.0
            logger.warning("KM player export was not confirmed: %s", exc)
            return False
        state.status = "saved"
        state.last_error = ""
        state.saved_at = datetime.now(timezone.utc).isoformat()
        state.file = result.file
        state.receipt_hash = digest
        state.accepted_through = accepted_through
        state.accepted_ids = accepted_ids
        self.next_due = now + 30.0
        self.retry_at = 0.0
        return True
