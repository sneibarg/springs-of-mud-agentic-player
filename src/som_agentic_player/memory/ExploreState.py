from dataclasses import dataclass, field

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class ExploreState:
    """Operator explore switch and the rooms gathered while it is on.

    The switch starts off. `explore on` selects cautious movement. Cautious
    scans one exit at a time. Steady uses one bare scan for every direction.
    Bold walks without scanning. `assertions` holds KM expressions for rooms
    visited while exploring.
    """

    enabled: bool = False
    risk: str = "cautious"
    scanned_visit_id: str = ""
    around_scanned: bool = False
    scanned_directions: list[str] = field(default_factory=list)
    occupied_directions: list[str] = field(default_factory=list)
    clear_directions: list[str] = field(default_factory=list)
    room_ids: list[str] = field(default_factory=list)
    assertions: list[str] = field(default_factory=list)

    def enable(self, risk: str = "cautious") -> None:
        if risk not in {"cautious", "steady", "bold"}:
            raise ValueError("explore.risk must be cautious, steady, or bold")
        self.enabled = True
        self.risk = risk

    def disable(self) -> None:
        self.enabled = False

    def note_direction(self, visit_id: str, direction: str, occupied: bool | None) -> None:
        """Record one directional scan. None means the reply could not be read."""
        if self.scanned_visit_id != visit_id:
            self.scanned_visit_id = visit_id
            self.around_scanned = False
            self.scanned_directions = []
            self.occupied_directions = []
            self.clear_directions = []
        if direction not in self.scanned_directions:
            self.scanned_directions.append(direction)
        if occupied is False:
            if direction not in self.clear_directions:
                self.clear_directions.append(direction)
            self.occupied_directions = [item for item in self.occupied_directions if item != direction]
            return
        if direction not in self.occupied_directions:
            self.occupied_directions.append(direction)
        self.clear_directions = [item for item in self.clear_directions if item != direction]

    def note_survey(self, visit_id: str, exits: list[str], occupied: list[str] | None) -> None:
        """Record one bare scan. None means the page was not a readable survey, so no exit is taken."""
        if self.scanned_visit_id != visit_id:
            self.scanned_visit_id = visit_id
            self.scanned_directions = []
            self.occupied_directions = []
            self.clear_directions = []
        blocked = set(exits if occupied is None else occupied)
        for direction in exits:
            self.note_direction(visit_id, direction, direction in blocked)
        self.around_scanned = True

    def to_review(self) -> dict:
        return {"enabled": self.enabled, "risk": self.risk, "scanned_visit_id": self.scanned_visit_id, "around_scanned": self.around_scanned, "scanned_directions": list(self.scanned_directions), "occupied_directions": list(self.occupied_directions), "clear_directions": list(self.clear_directions), "room_ids": list(self.room_ids), "assertions": list(self.assertions)}

    @classmethod
    def from_json(cls, data: dict) -> "ExploreState":
        payload = SharedUtil.snake_tree(data or {})
        enabled = payload.get("enabled", False)
        around_scanned = payload.get("around_scanned", False)
        risk = payload.get("risk", "cautious")
        if not isinstance(enabled, bool) or not isinstance(around_scanned, bool):
            raise ValueError("explore flags must be booleans")
        if risk not in {"cautious", "steady", "bold"}:
            raise ValueError("explore.risk must be cautious, steady, or bold")
        return cls(enabled=enabled, risk=risk, scanned_visit_id=str(payload.get("scanned_visit_id", "")), around_scanned=around_scanned, scanned_directions=list(payload.get("scanned_directions", [])), occupied_directions=list(payload.get("occupied_directions", [])), clear_directions=list(payload.get("clear_directions", [])), room_ids=list(payload.get("room_ids", [])), assertions=list(payload.get("assertions", [])))
