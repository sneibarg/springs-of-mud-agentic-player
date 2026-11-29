from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.play.KmSyntax import frame, now_has, request_frame


class RouteQuestion:
    def __init__(self, origin_room_id: str, destination_room_id: str, *, request: InferenceRequest | None = None):
        self.request = request or InferenceRequest.create("route")
        if self.request.kind != "route":
            raise ValueError("A route question requires a route request")
        self.origin = frame(self.request.player_name, "room", origin_room_id)
        self.destination = frame(self.request.player_name, "room", destination_room_id)

    def expressions(self) -> list[str]:
        root = request_frame(self.request, "Route")
        return [now_has(root, [("instance-of", "Som-Route"), ("som-route-from", self.origin), ("som-route-to", self.destination)]), f"(the som-route-exits of {root})", f"(the som-exit-direction of (the som-route-exits of {root}))"]
