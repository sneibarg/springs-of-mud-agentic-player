from dataclasses import dataclass

from som_agentic_player.knowledge.SituationAssertion import SituationAssertion
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class SituationFrame:
    reference: str
    assertions: tuple[SituationAssertion, ...]

    def values(self, slot: str, *, facet="own_properties") -> tuple:
        return tuple(value for assertion in self.assertions if assertion.slot == slot and assertion.facet == facet for value in assertion.values)

    def scalar(self, slot: str):
        values = self.values(slot)
        if not values:
            return None
        if len(values) != 1:
            raise ValueError(f"Expected a single assertion value for {slot}")
        return values[0]

    @classmethod
    def from_json(cls, data: dict) -> "SituationFrame":
        payload = SharedUtil.snake_tree(data)
        return cls(payload["reference"], tuple(SituationAssertion.from_json(item) for item in payload["assertions"]))
