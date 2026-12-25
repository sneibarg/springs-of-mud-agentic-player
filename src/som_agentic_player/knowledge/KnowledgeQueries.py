import hashlib
import json
from copy import deepcopy
from dataclasses import asdict

from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.knowledge import KnowledgeDecoders as decode
from som_agentic_player.knowledge import KnowledgeQuestions as question
from som_agentic_player.knowledge.InferenceCoordinator import InferenceCoordinator
from som_agentic_player.knowledge.KnowledgeResult import KnowledgeResult
from som_agentic_player.km.WorldFrameNames import WorldFrameNames


class KnowledgeQueries:
    """Session-bound typed queries. Caches contain conclusions, never confirmed live state."""

    def __init__(self, knowledge, memory, player, handoff, inputs):
        self.knowledge = knowledge
        self.memory = memory
        self.player = player
        self.handoff = handoff
        self.inputs = inputs
        self._contexts = {}

    def current(self, result: KnowledgeResult) -> bool:
        try:
            self.knowledge.revision
            stored = self.knowledge._conclusions.get(result.query_key)
            context = self._contexts.get(result.query_key)
            if stored is not result or context is None or result.request is None or result.status in {"stale", "failed", "invalid", "unavailable", "pending"}:
                return False
            return result.knowledge_revision == self.knowledge.revision and context.context_current(result.request)
        except (KmError, LookupError, ValueError, TypeError):
            return False

    def _run(self, kind, intent, factory, decoder, *, refresh=False):
        intent = deepcopy(intent)
        key = hashlib.sha256(json.dumps([kind, intent], sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()
        revision = self.knowledge.revision
        cached = self.knowledge._conclusions.get(key)
        if not refresh and cached is not None and self.current(cached):
            return cached
        settings = lambda: {"configuration": self.inputs(), "intent": intent, "knowledge_revision": self.knowledge.revision}
        runner = InferenceCoordinator(self.memory, self.knowledge, inputs=settings, player=self.player, handoff=self.handoff)
        request = None
        status, value, reason = "failed", None, ""
        try:
            if self.player is None:
                raise KmError("Typed learned-knowledge queries require a player situation")
            request = runner.begin({"gear": "regear"}.get(kind, kind))
            result = runner.evaluate(factory(request))
            status, value = decoder(result.answers)
            if not runner.current(request):
                status, value, reason = "stale", None, "Knowledge inputs changed while decoding the result"
        except KmError as exc:
            reason = str(exc)
            status = runner.session.inference.status
            if status not in {"blocked", "stale"}:
                status = "failed"
        except (ValueError, TypeError) as exc:
            status, value, reason = "invalid", None, str(exc)
        self.knowledge.query_revision += 1
        outcome = KnowledgeResult(kind, status, value, request, revision, self.knowledge.query_revision, key, reason=reason)
        self.knowledge._conclusions[key] = outcome
        self._contexts[key] = runner
        return outcome

    def commands(self, *, refresh=False):
        return self._run("commands", {}, question.commands, decode.commands, refresh=refresh)

    def provisions(self, *, refresh=False):
        return self._run("provisions", {}, question.provisions, decode.provisions, refresh=refresh)

    def area(self, level: int, *, refresh=False):
        return self._run("area", {"level": level}, lambda request: question.area(request, level), decode.area, refresh=refresh)

    def route(self, origin: str, destination: str, *, refresh=False):
        return self._run("route", {"origin": origin, "destination": destination}, lambda request: question.route(request, origin, destination, names=WorldFrameNames.from_memory(request.player_name, self.memory)), decode.route, refresh=refresh)

    def aggression(self, origin: str, destination: str, *, refresh=False):
        return self._run("aggression", {"origin": origin, "destination": destination}, lambda request: question.aggression(request, origin, destination, names=WorldFrameNames.from_memory(request.player_name, self.memory)), decode.aggression, refresh=refresh)

    def mobile(self, origin: str, goal, *, refresh=False):
        goal = deepcopy(goal)
        return self._run("mobile", {"origin": origin, "goal": asdict(goal)}, lambda request: question.mobile(request, origin, goal, self.memory.session.progress, names=WorldFrameNames.from_memory(request.player_name, self.memory)), decode.mobile, refresh=refresh)

    def gear(self, wanted, *, action="regear", risk="cautious", reserve=0, limit=16, refresh=False):
        wanted = list(wanted)
        options = {"action": action, "risk": risk, "reserve": reserve, "limit": limit}
        return self._run("gear", {"wanted": wanted, **options}, lambda request: question.gear(request, wanted, **options), decode.gear, refresh=refresh)
