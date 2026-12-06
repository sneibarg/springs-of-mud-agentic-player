from som_agentic_player.km.KmSyntax import frame, km_string, now_has, player_frame, seq, token


def room_assertions(player_name: str, rooms) -> list[str]:
    """KM expressions for explored rooms, ready for the player assertions route."""
    forms = []
    subjects = []
    for room in rooms:
        if not room.room_id or not str(room.name).strip():
            raise ValueError("An explored room needs an id and a name")
        room_subject = frame(player_name, "room", room.room_id)
        subjects.append(room_subject)
        exits = []
        for entry in room.exit_records:
            if not entry.active:
                continue
            subject = frame(player_name, "exit", entry.exit_id)
            exits.append(subject)
            forms.append(now_has(subject, [("instance-of", "Som-Room-Exit"), ("som-exit-direction", token(entry.direction))]))
        forms.append(now_has(room_subject, [("instance-of", "Som-Explored-Room"), ("som-place-name", km_string(room.name)), ("som-room-exit", seq(exits))]))
    if subjects:
        forms.append(now_has(player_frame(player_name), [("som-explored-room", seq(subjects))]))
    return forms
