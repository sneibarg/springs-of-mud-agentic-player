from dataclasses import dataclass

from som_agentic_player.memory.ProvisionSource import ProvisionSource
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class ProvisionSupply:
    sources: tuple[ProvisionSource, ...]
    open_shops: tuple[str, ...]
    food: tuple[str, ...]
    drink: tuple[str, ...]
    needs_evidence: tuple[str, ...]
    indexes_present: tuple[bool, ...]

    @classmethod
    def from_json(cls, data):
        data = SharedUtil.snake_tree(data)
        if len(data["indexes_present"]) != 3 or any(type(value) is not bool for value in data["indexes_present"]):
            raise ValueError("Provision index presence must contain three booleans")
        return cls(tuple(ProvisionSource.from_json(row) for row in data["sources"]), *(tuple(data[key]) for key in ("open_shops", "food", "drink", "needs_evidence", "indexes_present")))
