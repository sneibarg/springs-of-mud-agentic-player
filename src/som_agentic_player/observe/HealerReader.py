import re


def healer_menu_speaker(lines: list[str]) -> str:
    headers = [match.group("name") for line in lines if (match := re.fullmatch(r"(?P<name>.+) says 'I offer the following spells:'", line.strip())) is not None]
    if len(headers) != 1 or not any(line.strip() == "Type heal <type> to be healed." for line in lines):
        return ""
    return headers[0]


def healer_menu_line(line: str) -> bool:
    return re.fullmatch(r"(?:.+ says 'I offer the following spells:'|Type heal <type> to be healed\.|[a-z]+:\s+.+\s+\d+ gold)", line.strip()) is not None


def visible_healer(memory, speaker: str):
    """Match the server's service speaker without guessing among duplicate sightings."""
    def name_key(name):
        return re.sub(r"^(?:a|an|the)\s+", "", name.strip().casefold())

    if not speaker or speaker.casefold() == "someone":
        return None
    matches = [being for being in memory.current_beings() if name_key(being.name) == name_key(speaker)]
    return matches[0] if len(matches) == 1 and matches[0].kind != "player" else None
