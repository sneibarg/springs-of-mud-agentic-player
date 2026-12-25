"""The first assertion of a character seen on who. A later who does not replace it."""

from som_agentic_player.km.KmSyntax import character_bond, character_frame, km_string, now_has, player_frame, seq

# Who prints the class as its first three letters. The train view reads the full name.
_CLASS = {"mag": "mage", "mage": "mage", "cle": "cleric", "cleric": "cleric", "thi": "thief", "thief": "thief", "war": "warrior", "warrior": "warrior"}
# Copied onto the race. The train rules do not read the class frame for this stat.
_PRIMARY = {"mage": "intelligence", "cleric": "wisdom", "thief": "dexterity", "warrior": "strength"}
# Caller order from the class-race guide. Human has no race primary of its own.
_RACE = {"human": (), "elf": ("intelligence", "dexterity"), "dwarf": ("strength", "wisdom", "constitution"), "giant": ("strength", "constitution")}


def known(payload: dict) -> bool:
    return canonical(payload) is not None


def canonical(payload: dict):
    """The class name and race name, or None when who did not name a trainable pair."""
    if not isinstance(payload, dict):
        return None
    race = str(payload.get("race", "") or "").strip().lower()
    kind = str(payload.get("character_class", "") or "").strip().lower()
    if race not in _RACE or kind not in _CLASS:
        return None
    return _CLASS[kind], race


def forms(player: str, payload: dict) -> list[str]:
    """Name, class, and race. Level, title, and flags have no character slot."""
    if not isinstance(payload, dict):
        raise ValueError(reason(payload))
    if payload.get("self_character") is False:
        return _other(player, payload)
    return _self(player, payload)


def asserted(situation, *, name: str, self_character: bool) -> bool:
    """Whether the loaded situation already contains this character."""
    if situation is None:
        return False
    if self_character and _self_linked(situation):
        return True
    return _bond_named(situation, name)


def _self(player: str, payload: dict) -> list[str]:
    found = canonical(payload)
    if found is None:
        raise ValueError(reason(payload))
    kind, race = found
    class_frame = character_frame(player, "class")
    race_frame = character_frame(player, "race")
    return [now_has(class_frame, [("instance-of", "Som-Class"), ("som-class-name", kind)]), now_has(race_frame, [("instance-of", "Som-Race"), ("som-race-name", race), ("som-class-primary", _PRIMARY[kind]), ("som-race-primary", seq(_RACE[race]))]), now_has(player_frame(player), [("som-character-class", class_frame), ("som-character-race", race_frame)])]


def _other(player: str, payload: dict) -> list[str]:
    name = str(payload.get("name", "") or "").strip()
    if not name:
        raise ValueError("Who did not name the character")
    pairs = [("instance-of", "Som-Social-Connection"), ("som-bond-name", km_string(name))]
    found = canonical(payload)
    forms = []
    if found is not None:
        kind, race = found
        class_frame = character_frame(player, "class", name)
        race_frame = character_frame(player, "race", name)
        forms.extend([now_has(class_frame, [("instance-of", "Som-Class"), ("som-class-name", kind)]), now_has(race_frame, [("instance-of", "Som-Race"), ("som-race-name", race), ("som-class-primary", _PRIMARY[kind]), ("som-race-primary", seq(_RACE[race]))])])
        pairs.extend([("som-character-class", class_frame), ("som-character-race", race_frame)])
    forms.append(now_has(character_bond(player, name), pairs))
    return forms


def _self_linked(situation) -> bool:
    root = situation.frame(player_frame(situation.player_name))
    return root is not None and _linked(root, "som-character-class") and _linked(root, "som-character-race")


def _linked(frame, slot: str) -> bool:
    values = frame.values(slot)
    return len(values) == 1 and values[0].kind == "reference" and bool(values[0].value)


def _bond_named(situation, name: str) -> bool:
    target = str(name or "").strip().lower()
    if not target:
        return False
    for frame in situation.frames:
        values = frame.values("som-bond-name")
        if len(values) == 1 and values[0].kind in {"text", "symbol"} and str(values[0].value).strip().lower() == target:
            return True
    return False


def reason(payload: dict) -> str:
    race = str(payload.get("race", "") or "").strip() if isinstance(payload, dict) else ""
    kind = str(payload.get("character_class", "") or "").strip() if isinstance(payload, dict) else ""
    if not race and not kind:
        return "The who roster did not include the logged-in character"
    if race.lower() not in _RACE:
        return f"Who race {race!r} is not human, elf, dwarf, or giant"
    return f"Who class {kind!r} is not mage, cleric, thief, or warrior"
