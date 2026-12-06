from dataclasses import dataclass

from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.knowledge.AreaChoice import AreaChoice
from som_agentic_player.knowledge.AggressionAssessment import AggressionAssessment
from som_agentic_player.knowledge.CommandFact import CommandFact
from som_agentic_player.knowledge.GearRecovery import GearRecovery
from som_agentic_player.knowledge.MobileDestination import MobileDestination
from som_agentic_player.knowledge.RoutePlan import RoutePlan
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class KnowledgeResult:
    kind: str
    status: str
    value: tuple[CommandFact, ...] | AreaChoice | RoutePlan | MobileDestination | GearRecovery | AggressionAssessment | None
    request: InferenceRequest | None
    knowledge_revision: int
    query_revision: int
    query_key: str
    origin: str = "km"
    reason: str = ""

    def __bool__(self):
        raise TypeError("Inspect KnowledgeResult.status; nil and an empty result are distinct")

    @classmethod
    def from_json(cls, data: dict) -> "KnowledgeResult":
        data = SharedUtil.snake_tree(data)
        raw = data.pop("value", None)
        request = data.pop("request", None)
        factories = {"aggression": AggressionAssessment, "area": AreaChoice, "route": RoutePlan, "mobile": MobileDestination, "gear": GearRecovery}
        value = tuple(CommandFact.from_json(row) for row in raw) if raw is not None and data["kind"] == "commands" else factories[data["kind"]].from_json(raw) if raw is not None else None
        return cls(**data, value=value, request=InferenceRequest.from_json(request) if request is not None else None)
