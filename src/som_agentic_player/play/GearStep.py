from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class GearStep:
    frame: str
    kind: str | None
    item_frame: str | None
    source_frame: str | None
    route_frames: tuple[str, ...] | None
    cost: int | None

    @classmethod
    def from_json(cls, data: dict) -> "GearStep":
        data = SharedUtil.snake_tree(data)
        return cls(frame=data["frame"], kind=data["kind"], item_frame=data["item_frame"], source_frame=data["source_frame"], route_frames=tuple(data["route_frames"]) if data["route_frames"] is not None else None, cost=data["cost"])
