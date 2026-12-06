from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil
from som_agentic_player.knowledge.GearStep import GearStep


@dataclass(frozen=True)
class GearRecovery:
    planning_status: str | None
    strategy: tuple[GearStep, ...] | None
    next_step_frame: str | None
    cost: int | None
    projected_state_frame: str | None

    @classmethod
    def from_json(cls, data: dict) -> "GearRecovery":
        data = SharedUtil.snake_tree(data)
        return cls(planning_status=data["planning_status"], strategy=tuple(GearStep.from_json(step) for step in data["strategy"]) if data["strategy"] is not None else None, next_step_frame=data["next_step_frame"], cost=data["cost"], projected_state_frame=data["projected_state_frame"])
