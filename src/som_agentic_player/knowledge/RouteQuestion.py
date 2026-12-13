from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.km.KmSyntax import now_has, request_frame
from som_agentic_player.km.WorldFrameNames import WorldFrameNames


class RouteQuestion:
    def __init__(self, origin_room_id: str, destination_room_id: str, *, request: InferenceRequest | None = None, names=None):
        self.request = request or InferenceRequest.create("route")
        if self.request.kind != "route":
            raise ValueError("A route question requires a route request")
        names = names if names is not None else WorldFrameNames(self.request.player_name)
        self.origin = names.room(origin_room_id)
        self.destination = names.room(destination_room_id)

    def expressions(self) -> list[str]:
        root = request_frame(self.request, "Route")
        return [now_has(root, [("instance-of", "Som-Route"), ("som-route-from", self.origin), ("som-route-to", self.destination)]), f"(the som-route-exits of {root})", f"(the som-exit-direction of (the som-route-exits of {root}))"]
