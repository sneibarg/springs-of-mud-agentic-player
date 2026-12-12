import hashlib
import json
import logging
import time
from dataclasses import dataclass

from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.bootstrap.BootstrapCompletion import BootstrapCompletion
from som_agentic_player.evidence.HandoffPolicy import HandoffPolicy
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter

logger = logging.getLogger(__name__)


class _BatchLimit(Exception):
    pass


@dataclass(frozen=True)
class HandoffResult:
    status: str
    expressions: int = 0
    accepted: int = 0
    pending: int = 0


class EvidenceHandoff:
    """A bounded drive-thread writer with per-expression receipts and conservative query gating."""

    def __init__(self, memory, player, *, validate, policy: HandoffPolicy | None = None, clock=None, adapter=None, historical_session=None):
        self.memory = memory
        self.player = player
        self.validate = validate
        self.policy = policy or HandoffPolicy()
        self.clock = clock or time.monotonic
        self.active_session = memory.session
        self.historical = historical_session is not None
        self.session = historical_session if self.historical else memory.session
        history = []
        identity = self.session.identity
        for archived in memory.prior_sessions:
            if archived is self.session:
                break
            previous = archived.identity
            if identity is not None and previous is not None and (previous.agent_id, previous.account_id, previous.character_id, previous.player_name, previous.world_key) == (identity.agent_id, identity.account_id, identity.character_id, player.name, identity.world_key):
                history.append(archived.evidence)
        self.adapter = adapter or KmEvidenceAdapter(player.name, history=history)
        self.journal = self.session.evidence
        self.state = self.session.handoff
        if self.state.player_name and self.state.player_name != player.name:
            raise KmError("Handoff receipts belong to another player")
        self.state.player_name = player.name
        self.next_due = self.clock() + self.policy.interval_s
        self.retry_at = 0.0

    def guard(self) -> None:
        self.validate()
        if self.memory.session is not self.active_session or self.session.evidence is not self.journal or self.player.name != self.state.player_name:
            raise KmError("Handoff no longer owns the active memory session")

    def synchronize(self) -> bool:
        result = self.tick(reason="query")
        return result.status == "synchronized"

    def tick(self, *, reason: str = "periodic") -> HandoffResult:
        sent = 0
        accepted = 0
        pending = self.journal.pending()
        try:
            self.guard()
        except (KmError, LookupError) as exc:
            self._error(exc)
            return HandoffResult("identity_mismatch", pending=len(pending))
        now = self.clock()
        for record in pending:
            if record.observation_id in self.state.blocked:
                self.journal.defer(record.observation_id, self.state.blocked[record.observation_id])
        pending = self.journal.pending()
        if not self.historical:
            self.session.bootstrap.update_handoff(self.journal, self.state.blocked)
        if now < self.retry_at and reason not in {"bootstrap", "idle", "shutdown"}:
            return HandoffResult("backoff", pending=len(pending))
        runnable = [record for record in pending if record.observation_id not in self.state.blocked]
        blocked = len(pending) - len(runnable)
        completion_ready = not self.historical and self.session.bootstrap.ready(self.journal)
        review_blocked = any(record.transferable and record.observation_id in self.journal.review.reasons and record.observation_id not in self.journal.review.discarded_ids for record in self.journal.records)
        if not pending and not completion_ready:
            return HandoffResult("blocked" if review_blocked else "synchronized")
        if pending and not runnable and not completion_ready:
            return HandoffResult("blocked", pending=len(pending))
        if reason == "periodic" and now < self.next_due and len(runnable) < self.policy.pending_limit:
            return HandoffResult("blocked" if blocked or review_blocked else "pending" if pending else "synchronized", pending=len(pending))
        deadline = now + self.policy.time_budget_s
        logger.info("KM handoff started: reason=%s pending=%d blocked=%d max_expressions=%d time_budget=%.3fs.", reason, len(pending), len(self.state.blocked), self.policy.max_expressions, self.policy.time_budget_s)
        remaining = [self.policy.max_expressions]
        projection_remaining = [self.policy.max_projection_records]

        def project_next():
            self.guard()
            if projection_remaining[0] <= 0 or self.clock() >= deadline:
                return False
            projection_remaining[0] -= 1
            return True

        def submit(expression):
            self.guard()
            available = deadline - self.clock()
            if available <= 0 or remaining[0] <= 0:
                raise _BatchLimit()
            answer = self.player.assert_expression(expression, timeout_s=min(self.policy.request_timeout_s, available))
            self.guard()
            if not answer.ok or answer.errors:
                raise KmError(answer.message or "; ".join(answer.errors) or "KM rejected handoff expression")
            remaining[0] -= 1
            return answer

        try:
            observations = 0
            for record in runnable:
                if self.clock() >= deadline:
                    break
                if observations >= self.policy.max_observations or self.clock() >= deadline:
                    break
                observations += 1
                plan = self.adapter.plan(record, self.journal, proceed=project_next)
                self.guard()
                if plan is None:
                    break
                if plan.observation_id != record.observation_id or plan.player_name != self.player.name:
                    raise KmError("Mapping plan identity does not match handoff")
                digest = hashlib.sha256(json.dumps([plan.status, plan.expressions, plan.unmapped, getattr(self.adapter, "prefix_fingerprint", "")]).encode("utf-8")).hexdigest()
                previous = self.state.plan_hashes.get(record.observation_id)
                if previous is not None and previous != digest:
                    raise KmError("An in-flight mapping plan changed; controlled reprojection is required")
                self.state.plan_hashes[record.observation_id] = digest
                index = self.state.next_expression.get(record.observation_id, 0)
                logger.info("KM handoff evidence=%s kind=%s status=%s expression=%d/%d.", record.observation_id, record.kind, plan.status, index, len(plan.expressions))
                if index < 0 or index > len(plan.expressions):
                    raise KmError("Invalid handoff expression receipt")
                if plan.status != "mapped":
                    self.state.blocked[record.observation_id] = "; ".join(plan.unmapped) or "No transferable mapping"
                    self.journal.defer(record.observation_id, self.state.blocked[record.observation_id])
                    logger.warning("Moved evidence %s to operator review: status=%s reason=%s receipt=%d/%d. Supported work will continue.", record.observation_id, plan.status, self.state.blocked[record.observation_id], index, len(plan.expressions))
                    continue
                while index < len(plan.expressions):
                    submit(plan.expressions[index])
                    index += 1
                    self.state.next_expression[record.observation_id] = index
                self.guard()
                self.journal.acknowledge([record.observation_id])
                accepted += 1
                self._coverage()
            self._coverage()
            if not self.historical and self.session.bootstrap.ready(self.journal):
                BootstrapCompletion(self.memory, assertion=submit).publish(self.player)
            self.state.last_error = ""
        except _BatchLimit:
            pass
        except (KmError, LookupError, ValueError, TypeError) as exc:
            self._error(exc)
            self.retry_at = self.clock() + self.policy.retry_delay_s
            self.next_due = self.retry_at
            sent = self.policy.max_expressions - remaining[0]
            self._coverage()
            logger.warning("KM handoff failed: reason=%s expressions=%d accepted=%d pending=%d retry_delay=%.3fs.", reason, sent, accepted, len(self.journal.pending()), self.policy.retry_delay_s)
            return HandoffResult("failed", sent, accepted, len(self.journal.pending()))
        self._coverage()
        sent = self.policy.max_expressions - remaining[0]
        self.retry_at = 0.0
        pending = self.journal.pending()
        continuing = any(record.observation_id not in self.state.blocked for record in pending)
        self.next_due = self.clock() + (0.0 if continuing else self.policy.interval_s)
        review_ids = set(self.journal.review.active_ids())
        status = "blocked" if any(record.transferable and record.observation_id in review_ids for record in self.journal.records) else "pending" if pending else "synchronized"
        logger.info("KM handoff finished: reason=%s status=%s expressions=%d accepted=%d pending=%d review=%d accepted_through=%d elapsed=%.3fs.", reason, status, sent, accepted, len(pending), len(self.journal.review.active_ids()), self.state.accepted_through, self.clock() - now)
        return HandoffResult(status, sent, accepted, len(pending))

    def _coverage(self) -> None:
        covered = 0
        for record in self.journal.records:
            if not record.transferable:
                continue
            if record.observation_id not in self.journal.accepted_ids:
                break
            covered = record.sequence
        self.state.accepted_through = covered
        if not self.historical:
            self.session.bootstrap.update_handoff(self.journal, self.state.blocked)

    def _error(self, error) -> None:
        message = str(error)
        if message != self.state.last_error:
            logger.warning("Evidence handoff was not completed: %s", message)
        self.state.last_error = message
