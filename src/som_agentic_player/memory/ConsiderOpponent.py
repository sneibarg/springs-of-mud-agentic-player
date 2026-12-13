from dataclasses import dataclass

from som_agentic_player.text.OutputPatterns import match_output


# Text from springs-of-mud-server Info.do_consider, in the order the server tests level difference.
_VERDICTS = (('consider_naked', 'naked', 'safe'), ('consider_no_match', 'no_match', 'safe'), ('consider_easy_kill', 'easy_kill', 'safe'), ('consider_even', 'even', 'even'), ('consider_lucky', 'lucky', 'risky'), ('consider_laughs', 'laughs', 'risky'), ('consider_death', 'death', 'fatal'))

# Guards and position checks on the consider command. These are not fight estimates.
_REFUSALS = {"consider killing whom?", "they're not here.", "don't even think about it.", "lie still; you are dead.", "you are hurt far too bad for that.", "you are too stunned to do that.", "in your dreams, or what?"}


@dataclass(frozen=True)
class ConsiderOpponent:
    target: str
    subject: str
    kind: str
    outlook: str
    verdict: str
    text: str
    consider_mark: str = ""
    npc_type: str = ""

    @property
    def estimated(self) -> bool:
        return self.outlook in {"safe", "even", "risky", "fatal"}


def parse_consider(target: str, lines: list[str], *, kind: str) -> ConsiderOpponent:
    """Read one `consider` reply. `target` is the name the agent typed."""
    body = [line.strip() for line in lines if line and line.strip()]
    text = "\n".join(body)
    subject = target.strip()
    outlook = "unknown"
    verdict = "unrecognized"
    mark = ""
    npc_type = ""
    reasons = {"the shopkeeper wouldn't like that.": ("shopkeeper", "shopkeeper"), "i don't think mota would approve.": ("mota", ""), "you don't own that monster.": ("charmed", "charmed"), "not in this room.": ("room", "")}
    for line in body:
        refusal = line.lower()
        if refusal in reasons:
            mark, npc_type = reasons[refusal]
        elif refusal.startswith("but ") and refusal.endswith("so cute and cuddly..."):
            mark, npc_type = "pet", "pet"
        if refusal in _REFUSALS:
            subject = target.strip()
            outlook = "unknown"
            verdict = "refused"
            if not mark:
                mark = "refused"
            continue
        for pattern, verdict_name, outlook_name in _VERDICTS:
            match = match_output(pattern, line)
            if match is None:
                continue
            named = match.get("name")
            if named:
                subject = named.strip()
            outlook = outlook_name
            verdict = verdict_name
            if mark not in {"shopkeeper", "mota", "pet", "charmed"}:
                mark, npc_type = "mobile", ""
    if mark in {"shopkeeper", "mota", "pet", "charmed"}:
        outlook, verdict = "unknown", "refused"
    return ConsiderOpponent(target=target.strip(), subject=subject, kind=kind, outlook=outlook, verdict=verdict, text=text, consider_mark=mark, npc_type=npc_type)
