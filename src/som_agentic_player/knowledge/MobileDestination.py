from dataclasses import dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class MobileDestination:
    search_status: str | None
    encounter_frame: str | None
    room_frame: str | None
    route_frames: tuple[str, ...] | None
    evidence_needed: tuple[str, ...] | None

    @classmethod
    def from_json(cls, data: dict) -> "MobileDestination":
        data = SharedUtil.snake_tree(data)
        return cls(search_status=data["search_status"], encounter_frame=data["encounter_frame"], room_frame=data["room_frame"], route_frames=tuple(data["route_frames"]) if data["route_frames"] is not None else None, evidence_needed=tuple(data["evidence_needed"]) if data["evidence_needed"] is not None else None)
