from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.play.KmSyntax import frame, now_has, request_frame


class AggressionQuestion:
    def __init__(self, origin_room_id: str, destination_room_id: str, *, request: InferenceRequest | None = None):
        self.request = request or InferenceRequest.create("aggression")
        if self.request.kind != "aggression":
            raise ValueError("An aggression question requires an aggression request")
        self.origin = frame(self.request.player_name, "room", origin_room_id)
        self.destination = frame(self.request.player_name, "room", destination_room_id)

    def expressions(self) -> list[str]:
        root = request_frame(self.request, "Danger")
        pairs = [("instance-of", "Som-Aggression-View"), ("som-danger-from", self.origin), ("som-danger-to", self.destination)]
        return [now_has(root, pairs)] + [f"(the {slot} of {root})" for slot in ("som-aggressive-mobile", "som-wandering-aggressive", "som-danger-route", "som-danger-wanderer")]
