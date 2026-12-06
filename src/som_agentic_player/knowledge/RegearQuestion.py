from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.evidence.KmGearEvidence import number
from som_agentic_player.km.KmSyntax import frame, now_has, request_frame, seq


class RegearQuestion:
    def __init__(self, wanted_item_ids: list[str], *, action: str = "regear", risk: str = "cautious", reserve: int = 0, limit: int = 16, request: InferenceRequest | None = None):
        self.request = request or InferenceRequest.create("regear")
        if self.request.kind != "regear" or action not in {"regear", "replace"} or risk not in {"cautious", "steady", "bold"}:
            raise ValueError("Invalid regear request, action, or risk")
        self.wanted = tuple(frame(self.request.player_name, "gear", identifier) for identifier in wanted_item_ids)
        if len(set(self.wanted)) != len(self.wanted):
            raise ValueError("Wanted gear identities must be distinct")
        self.action = action
        self.risk = risk
        self.reserve = number(reserve)
        self.limit = number(limit)

    def expressions(self) -> list[str]:
        goal = request_frame(self.request, "GearGoal")
        root = request_frame(self.request, "Regear")
        goal_pairs = [("instance-of", "Som-Gear-Goal"), ("som-gear-action", self.action), ("som-gear-risk", self.risk), ("som-gear-wanted", seq(self.wanted))]
        # Resolve the currently indexed confirmed state inside this player situation.
        pairs = [("instance-of", "Som-Regear-Request"), ("som-regear-goal", goal), ("som-regear-start", f"(the som-gear-state of *{self.request.player_name})"), ("som-regear-reserve-in", self.reserve), ("som-regear-limit-in", self.limit)]
        return [now_has(goal, goal_pairs), now_has(root, pairs)] + [f"(the {slot} of {root})" for slot in ("som-regear-status", "som-regear-strategy", "som-regear-next-step", "som-regear-cost")]
