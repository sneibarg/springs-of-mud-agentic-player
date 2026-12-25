import re
from dataclasses import dataclass


_SKILL = re.compile(r"(?P<name>[A-Za-z][A-Za-z '-]*?)\s{2,}(?P<percent>\d{1,3})%\s*")
_STATS = {"hp", "mana", "str", "int", "wis", "dex", "con"}
_STAT_NAMES = {"strength": "str", "intelligence": "int", "wisdom": "wis", "dexterity": "dex", "constitution": "con"}
_TRAIN_GAINS = {"Your durability increases!": "hp", "Your power increases!": "mana", "Your strength increases!": "str", "Your intelligence increases!": "int", "Your wisdom increases!": "wis", "Your dexterity increases!": "dex", "Your constitution increases!": "con"}
_PROTECTED = {"shopkeeper", "pet", "charmed", "healer", "changer"}
_SERVICE_MARKS = {"", "room", "mota"}


@dataclass(frozen=True)
class TrainingReply:
    role: str = ""
    absent_role: str = ""
    practices: int | None = None
    trains: int | None = None
    skills: tuple = ()
    train_stats: tuple = ()
    practice_listed: bool = False
    train_listed: bool = False
    practice_exhausted: bool = False
    train_exhausted: bool = False
    train_nothing_left: bool = False
    skipped_skill: str = ""
    skipped_stat: str = ""
    spent_practice: str = ""
    spent_train: bool = False


def training_reply_line(line: str) -> bool:
    text = line.strip()
    if not text:
        return False
    if skill_entries(text) is not None or text in _TRAIN_GAINS or text in {"You can't do that here.", "You can't practice that.", "You have no practice sessions left.", "You don't have enough training sessions."}:
        return True
    return re.fullmatch(r"You have \d+ practice sessions left\.|You have \d+ training sessions\.|You can train: (?:hp|mana|str|int|wis|dex|con)(?: (?:hp|mana|str|int|wis|dex|con))*\.|You have nothing left to train, you .+!|You (?:practice|are now learned at|are already learned at) .+|Your (?:strength|intelligence|wisdom|dexterity|constitution) is already at maximum\.", text) is not None


def skill_entries(line: str):
    text = line.strip()
    matches = list(_SKILL.finditer(text))
    if not matches:
        return None
    cursor = 0
    found = []
    for match in matches:
        if text[cursor:match.start()].strip():
            return None
        percent = int(match.group("percent"))
        name = match.group("name").strip()
        if not name or not 0 <= percent <= 100:
            return None
        found.append((name, percent))
        cursor = match.end()
    return found if not text[cursor:].strip() else None


def unique_service_being(memory):
    """One visible nonplayer may receive a service role. Shopkeepers, pets, charmed beings, healers, and changers stay as they are."""
    matches = [being for being in memory.current_beings() if being.kind != "player" and being.consider_mark in _SERVICE_MARKS and being.npc_type not in _PROTECTED]
    return matches[0] if len(matches) == 1 else None


def read_training(command: str, lines: list[str]) -> TrainingReply | None:
    """Classify one practice or train reply. A bare practice list does not prove a practitioner is present."""
    verb, _, argument = command.strip().partition(" ")
    verb = verb.lower()
    if verb not in {"train", "practice"}:
        return None
    body = [line.strip() for line in lines if line.strip()]
    if not body or any(not training_reply_line(line) for line in body):
        return None
    if "You can't do that here." in body and (verb == "train" or argument):
        return TrainingReply(absent_role="trainer" if verb == "train" else "practitioner")
    skills = []
    practices = trains = None
    practice_listed = train_listed = False
    stats = []
    role = absent = ""
    practice_exhausted = train_exhausted = nothing_left = False
    skipped_skill = skipped_stat = spent_practice = ""
    spent_train = False
    for text in body:
        entries = skill_entries(text)
        if entries is not None:
            skills.extend(entries)
            practice_listed = True
            continue
        sessions = re.fullmatch(r"You have (?P<count>\d+) practice sessions left\.", text)
        if sessions is not None:
            practices = int(sessions.group("count"))
            practice_listed = True
            continue
        if text == "You have no practice sessions left.":
            practices = 0
            practice_exhausted = True
            continue
        trained = re.fullmatch(r"You have (?P<count>\d+) training sessions\.", text)
        if trained is not None:
            trains = int(trained.group("count"))
            role = "trainer"
            continue
        options = re.fullmatch(r"You can train: (?P<stats>.+)\.", text)
        if options is not None:
            stats = options.group("stats").split()
            if any(stat not in _STATS for stat in stats):
                return None
            train_listed = True
            role = "trainer"
            continue
        if text.startswith("You have nothing left to train, you ") and text.endswith("!"):
            nothing_left = True
            train_exhausted = True
            role = "trainer"
            continue
        if text == "You don't have enough training sessions.":
            trains = 0
            train_exhausted = True
            role = "trainer"
            continue
        if text in _TRAIN_GAINS:
            role = "trainer"
            spent_train = True
            continue
        maximum = re.fullmatch(r"Your (?P<stat>strength|intelligence|wisdom|dexterity|constitution) is already at maximum\.", text)
        if maximum is not None:
            skipped_stat = _STAT_NAMES[maximum.group("stat")]
            role = "trainer"
            continue
        if text == "You can't practice that.":
            role = "practitioner"
            skipped_skill = argument
            continue
        learned = re.fullmatch(r"You are already learned at (?P<name>.+)\.", text)
        if learned is not None:
            role = "practitioner"
            skipped_skill = learned.group("name").strip()
            continue
        practiced = re.fullmatch(r"You (?:practice|are now learned at) (?P<name>.+)\.", text)
        if practiced is not None:
            role = "practitioner"
            spent_practice = practiced.group("name").strip()
            if text.startswith("You are now learned at "):
                skipped_skill = spent_practice
    return TrainingReply(role, absent, practices, trains, tuple(skills), tuple(stats), practice_listed, train_listed, practice_exhausted, train_exhausted, nothing_left, skipped_skill, skipped_stat, spent_practice, spent_train)
