from som_agentic_player.km.KmSyntax import frame, world_frame


class WorldFrameNames:
    """Resolve readable world references from captured labels, without global name state."""

    def __init__(self, player_name, room_names=None, mobile_names=None):
        self.player_name = player_name
        self.room_names = room_names if room_names is not None else {}
        self.mobile_names = mobile_names if mobile_names is not None else {}

    def room(self, identifier):
        label = self.room_names.get(identifier)
        return world_frame(self.player_name, "room", identifier, label) if label else frame(self.player_name, "room", identifier)

    def mobile(self, identifier):
        label = self.mobile_names.get(identifier)
        return world_frame(self.player_name, "encounter", identifier, label) if label else frame(self.player_name, "encounter", identifier)

    def npc(self, identifier, name):
        return world_frame(self.player_name, "npc", identifier, self.mobile_names.get(identifier, name))

    def exit(self, observation_id, identifier, direction, room_id):
        identity = observation_id + ":" + identifier if observation_id else identifier
        label = self.room_names.get(room_id, "room") + "-" + direction
        return world_frame(self.player_name, "exit", identity, label)

    def reading(self, observation_id, identifier, name):
        return world_frame(self.player_name, "reading", observation_id + ":" + identifier, self.mobile_names.get(identifier, name))

    @classmethod
    def from_memory(cls, player_name, memory):
        names = cls(player_name)
        for session in (*memory.prior_sessions, memory.session):
            if session.identity is not None and session.identity.player_name != player_name.removeprefix("*"):
                continue
            for record in session.evidence.records:
                if record.observation_id not in session.evidence.accepted_ids or record.kind not in {"room", "consider", "observation", "score"} or not record.transferable:
                    continue
                payload = record.payload
                room = payload.get("room")
                if record.kind == "room" and payload.get("complete") and isinstance(room, dict) and room.get("room_id") and isinstance(room.get("name"), str) and room["name"].strip():
                    names.room_names.setdefault(room["room_id"], room["name"])
                for being in payload.get("beings", ()):
                    if isinstance(being, dict) and being.get("kind") in {"mobile", "npc", "player"} and being.get("being_id") and isinstance(being.get("name"), str) and being["name"].strip():
                        names.mobile_names.setdefault(being["being_id"], being["name"])
        for room in memory.rooms():
            names.room_names.setdefault(room.room_id, room.name)
        for kind in ("players", "mobiles", "npcs"):
            for being in getattr(memory, kind)():
                names.mobile_names.setdefault(being.being_id, being.name)
        return names
