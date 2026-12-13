from dataclasses import dataclass

from som_agentic_player.knowledge.AssertionValue import AssertionValue
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class SituationAssertion:
    situation: str
    subject: str
    slot: str
    values: tuple[AssertionValue, ...]
    facet: str = "own_properties"

    @classmethod
    def from_json(cls, data: dict) -> "SituationAssertion":
        payload = SharedUtil.snake_tree(data)
        return cls(payload["situation"], payload["subject"], payload["slot"], tuple(AssertionValue.from_json(item) for item in payload["values"]), payload.get("facet", "own_properties"))
