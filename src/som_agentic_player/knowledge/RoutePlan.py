from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil
from som_agentic_player.knowledge.RouteStep import RouteStep


@dataclass(frozen=True)
class RoutePlan:
    steps: tuple[RouteStep, ...]

    @classmethod
    def from_json(cls, data: dict) -> "RoutePlan":
        data = SharedUtil.snake_tree(data)
        return cls(steps=tuple(RouteStep.from_json(step) for step in data["steps"]))
