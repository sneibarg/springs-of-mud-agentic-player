from som_agentic_player.km.KmSyntax import km_string, now_has, player_frame, seq, token
from som_agentic_player.evidence.KmGearEvidence import boolean
from som_agentic_player.km.WorldFrameNames import WorldFrameNames


def room_assertions(player_name: str, rooms) -> list[str]:
    """KM expressions for explored rooms, ready for the player assertions route."""
    forms = []
    subjects = []
    names = WorldFrameNames(player_name)
    for room in rooms:
        if not room.room_id or not str(room.name).strip():
            raise ValueError("An explored room needs an id and a name")
        names.room_names.setdefault(room.room_id, room.name)
        room_subject = names.room(room.room_id)
        subjects.append(room_subject)
        exits = []
        for entry in room.exit_records:
            if not entry.active:
                continue
            subject = names.exit("", entry.exit_id, entry.direction, room.room_id)
            exits.append(subject)
            forms.append(now_has(subject, [("instance-of", "Som-Room-Exit"), ("som-exit-direction", token(entry.direction))]))
        pairs = [("instance-of", "Som-Explored-Room"), ("som-place-name", km_string(room.name)), ("som-room-exit", seq(exits))]
        if room.safe_room is not None:
            if not isinstance(room.safe_room, bool):
                raise ValueError("Room safety must be an observed boolean")
            pairs.append(("som-safe-room", boolean(room.safe_room)))
        forms.append(now_has(room_subject, pairs))
    if subjects:
        forms.append(now_has(player_frame(player_name), [("som-explored-room", seq(subjects))]))
    return forms
