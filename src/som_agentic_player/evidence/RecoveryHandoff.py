import time

from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff, HandoffResult
from som_agentic_player.km.KmSyntax import now_has, player_frame


class RecoveryHandoff:
    """Drain historical prefixes before new facts, without restoring tactical authority."""

    def __init__(self, memory, binding, *, clock=None):
        self.memory = memory
        self.binding = binding
        self.clock = clock or time.monotonic
        self.live = EvidenceHandoff(memory, binding, validate=binding.guard, clock=self.clock)
        self.state = self.live.state
        self.worker = None
        self.recovered = None
        self.reset_index = 0
        self.replaying = True
        self.retry_at = 0.0

    def guard(self):
        self.live.guard()
        if self.worker is not None and not any(session is self.recovered for session in self.memory.prior_sessions):
            raise KmError("Recovered evidence archive changed during replay")
        for session in self.memory.prior_sessions:
            if session.recovery_pending:
                self.binding.validate_history(session)

    def synchronize(self):
        return self.tick(reason="query").status == "synchronized"

    def tick(self, *, reason="periodic"):
        try:
            self.guard()
            if self.clock() < self.retry_at:
                return HandoffResult("recovery_backoff")
            recovered = next((session for session in self.memory.prior_sessions if session.recovery_pending), None)
            if recovered is None:
                return self.live.tick(reason=reason)
            if recovered is not self.recovered:
                self.recovered = recovered
                self.worker = EvidenceHandoff(self.memory, self.binding, validate=self.guard, historical_session=recovered, clock=self.clock)
                self.reset_index = 0
                self.replaying = True
            if self.replaying:
                result = self.worker.tick(reason=reason)
                if result.status != "synchronized":
                    return HandoffResult("recovery_" + result.status, result.expressions, result.accepted, result.pending)
                self.replaying = False
                return HandoffResult("recovery_pending", result.expressions, result.accepted, result.pending)
            # Old command/gear indexes must never license a new login. These replacements are idempotent.
            resets = [now_has(player_frame(self.binding.name), [("som-known-command", "(:seq)")]), now_has(player_frame(self.binding.name), [("som-gear-state", "nil")])]
            while self.reset_index < len(resets):
                answer = self.binding.assert_expression(resets[self.reset_index], timeout_s=1.0)
                self.guard()
                if not answer.ok or answer.errors:
                    raise KmError("Historical tactical indexes were not invalidated")
                self.reset_index += 1
            recovered.recovery_pending = False
            self.worker = None
            return HandoffResult("recovery_pending", len(resets), pending=len(self.memory.session.evidence.pending()))
        except (KmError, LookupError, ValueError) as exc:
            self.state.last_error = str(exc)
            self.retry_at = self.clock() + 5.0
            return HandoffResult("recovery_failed", pending=len(self.memory.session.evidence.pending()))
