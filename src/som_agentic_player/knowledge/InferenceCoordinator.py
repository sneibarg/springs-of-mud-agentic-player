import hashlib
import json
from dataclasses import asdict

from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.knowledge.InferenceResult import InferenceResult


class InferenceCoordinator:
    """One immutable request context, checked around each retained inference call and use."""

    def __init__(self, memory, knowledge, *, inputs, player=None, km=None, handoff=None):
        self.memory = memory
        self.knowledge = knowledge
        self.inputs = inputs
        self.player = player
        self.player_name = player.name if player is not None else "Isolated"
        self.km = km
        self.handoff = handoff
        self.session = memory.session
        self.identity = self.session.identity
        self.lease = None
        self.answered = None

    def _guard(self) -> None:
        if self.memory.session is not self.session or self.session.identity is not self.identity:
            raise KmError("Inference session changed")
        if self.player is not None and self.player.name != self.player_name:
            raise KmError("Inference player changed")
        if self.handoff is not None:
            self.handoff.guard()
        elif self.identity is not None:
            raise KmError("Bound inference requires the session synchronization guard")
        if self.player is None and (self.identity is not None or self.handoff is not None):
            raise KmError("Baseline evaluation cannot consume retained player knowledge")

    def _hashes(self) -> tuple[str, str]:
        session = self.session
        state = {"wealth": session.wealth.to_review(), "provisions": session.provisions.to_review(), "intent": session.intent.to_review(), "identity": session.identity.to_review() if session.identity is not None else None, "stream": session.evidence.stream_id, "sequence": len(session.evidence.records), "accepted": sorted(session.evidence.accepted_ids), "progress": asdict(session.progress), "combat": session.combat.to_review(), "visit": session.room.to_review(), "pending": asdict(session.pending_action) if session.pending_action is not None else None, "prompt": session.last_prompt, "fragments": list(session.observation_lines), "available": [command.name for command in session.available_commands.records()], "commands_observed": session.commands_observed, "commands": [asdict(command) for command in self.memory.commands()], "unread": [session.look_unread, session.score_unread, session.areas_unread], "rooms": [room.to_review() for room in self.memory.rooms()], "beings": [asdict(being) for kind in ("players", "mobiles", "npcs") for being in getattr(self.memory, kind)()], "considers": [asdict(reading) for reading in self.memory.considers()], "knowledge_revision": self.knowledge.revision, "knowledge": self.knowledge.to_checkpoint()}
        digest = lambda value: hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
        return digest(state), digest(self.inputs())

    def begin(self, kind: str = "level") -> InferenceRequest:
        self._guard()
        if self.handoff is not None and not self.handoff.synchronize():
            self.session.inference.active_request = None
            self.session.inference.status = "blocked"
            self.session.inference.error = "Relevant evidence is not synchronized"
            self.lease = None
            self.answered = None
            raise KmError("Relevant evidence is not synchronized")
        self._guard()
        hashes = self._hashes()
        state = self.session.inference
        state.observe(*hashes)
        identity = self.identity
        request = InferenceRequest.create(kind, session_id=identity.session_id if identity is not None else self.session.evidence.stream_id or "isolated", player_name=self.player_name, evidence_revision=state.evidence_revision, goal_revision=state.goal_revision, input_hash=hashes[0], goal_hash=hashes[1], synchronized_sequence=len(self.session.evidence.records) if self.handoff is not None else 0)
        state.active_request = request
        state.status = "pending"
        state.error = ""
        self.lease = None
        self.answered = None
        return request

    def current(self, request) -> bool:
        try:
            self._guard()
            if self.session.inference.active_request is not request:
                return False
            hashes = self._hashes()
            state = self.session.inference
            state.observe(*hashes)
            ready = self.handoff is None or not self.session.evidence.pending()
            if state.active_request is request and (request.input_hash, request.goal_hash) == hashes and ready:
                return True
        except (KmError, LookupError, ValueError, TypeError):
            pass
        self.session.inference.status = "stale"
        self.session.inference.error = "Inference inputs or session changed"
        return False

    def context_current(self, request) -> bool:
        """Validate cached conclusions without superseding the active evaluation."""
        try:
            self._guard()
            if request.player_name != self.player_name:
                return False
            return (request.input_hash, request.goal_hash) == self._hashes() and (self.handoff is None or not self.session.evidence.pending())
        except (KmError, LookupError, ValueError, TypeError):
            return False

    def evaluate(self, question):
        request = question.request
        if self.session.inference.active_request is not request:
            raise KmError("Inference request was superseded")
        results = []
        expressions = question.expressions()
        try:
            if self.session.inference.status != "pending":
                raise KmError("An inference attempt requires a new request identity")
            if not self.current(request):
                raise KmError("Inference request is stale before submission")
            self.session.inference.status = "evaluating"
            if self.player is None:
                if request.kind != "level" or self.km is None:
                    raise KmError("Retained knowledge questions require a player situation")
                results = self.km.baseline(expressions)
                self._check(results)
            else:
                for index, expression in enumerate(expressions):
                    if not self.current(request):
                        raise KmError("Inference inputs changed during submission")
                    is_query = index >= question.query_start if hasattr(question, "query_start") else expression.startswith("(the ")
                    answer = self.player.query(expression) if is_query else self.player.assert_expression(expression)
                    self._check([answer])
                    results.append(answer)
                    if not self.current(request):
                        raise KmError("Inference inputs changed during evaluation")
            if len(results) != len(expressions) or not self.current(request):
                raise KmError("Inference result is incomplete or stale")
            self.session.inference.status = "answered"
            self.answered = InferenceResult(request, tuple(results))
            return self.answered
        except (KmError, ValueError) as exc:
            if self.session.inference.status != "stale":
                self.session.inference.status = "failed"
            self.session.inference.error = str(exc)
            raise

    def accept(self, result, apply) -> bool:
        if self.session.inference.status != "answered" or result is not self.answered or not self.current(result.request):
            return False
        request = result.request
        apply()
        self._guard()
        hashes = self._hashes()
        self.session.inference.observe(*hashes)
        self.lease = (request, hashes)
        self.session.inference.status = "accepted"
        return True

    def action_ready(self) -> bool:
        try:
            self._guard()
            hashes = self._hashes()
            self.session.inference.observe(*hashes)
            if self.lease is not None and self.session.inference.active_request is self.lease[0] and hashes == self.lease[1] and (self.handoff is None or not self.session.evidence.pending()):
                return True
        except (KmError, LookupError, ValueError, TypeError):
            pass
        self.session.inference.status = "stale"
        self.session.inference.error = "Inference inputs changed before action"
        return False

    @staticmethod
    def _check(results) -> None:
        for answer in results:
            if not answer.ok or answer.errors:
                raise KmError(answer.message or "; ".join(answer.errors) or "KM inference failed")
