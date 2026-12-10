from som_agentic_player.text.OutputPatterns import match_output

_AROUND = "Looking around you see:"


class ScanReading:
    """One `scan <direction>` reply, covering up to three rooms ahead."""

    def __init__(self, direction: str, names: list[str]):
        self.direction = direction
        self.names = names
        self.occupied = bool(names)

    @classmethod
    def parse(cls, lines: list[str]) -> "ScanReading | None":
        body = [line.strip() for line in lines if line.strip()]
        match = next((found for line in body if (found := match_output('peer', line)) is not None), None)
        if match is None:
            return None
        direction = match["direction"].lower()
        names = []
        for line in body:
            sighting = match_output('sighting', line)
            if sighting is None or (sighting["place"] or "").lower() != direction:
                continue
            name = sighting["name"].strip()
            if name and name not in names:
                names.append(name)
        return cls(direction, names)

    @classmethod
    def survey(cls, lines: list[str]) -> dict[str, list[str]] | None:
        """Names seen nearby in each direction on a bare `scan`. None means the page was not that survey."""
        body = [line.strip() for line in lines if line.strip()]
        if not body or body[0] != _AROUND:
            return None
        found: dict[str, list[str]] = {}
        for line in body[1:]:
            match = match_output('nearby', line)
            if match is None:
                continue
            direction = match["direction"].lower()
            name = match["name"].strip()
            names = found.setdefault(direction, [])
            if name and name not in names:
                names.append(name)
        return found
