import re
from uuid import uuid4

from som_agentic_player.observe.MemoryObservation import observe_line


_ENVIRONMENT = {"The sky is getting cloudy.", "It starts to rain.", "The clouds disappear.", "Lightning flashes in the sky.", "The rain stopped.", "The lightning has stopped.", "The day has begun.", "The sun rises in the east.", "The sun slowly disappears in the west.", "The night has begun."}
_SPEECH = re.compile(r"^(?P<actor>.+?) (?P<channel>says|say|tells you|tells the group|tell the group|tells your group|tell|asks|ask|exclaims|exclaim|whispers|whisper|yells|yell|shouts|shout|gossips|gossip|chats|chat|auctions|auction|sings|sing|congratulates|congratulate|grats|gtells|gtell|immtalks|immtalk|prays|pray|oocs|ooc|questions|question|answers|answer|quotes|quote|clans|clan) '(?P<message>.*)'[.!]?$", re.IGNORECASE)
_ARRIVAL = re.compile(r"^(?P<actor>.+?) (?:has arrived|arrives(?: from .+)?|appears(?: .+)?)[.!]$", re.IGNORECASE)
_DEPARTURE = re.compile(r"^(?P<actor>.+?) (?:leaves(?: .+)?|has left|disappears(?: .+)?|vanishes(?: .+)?|flees(?: .+)?)[.!]$", re.IGNORECASE)
_EXCHANGE = re.compile(r"^(?P<actor>.+?) (?P<action>gets?|drops?|gives?|puts?|buys?|sells?|wears?|wields?|holds?|removes?|donates?|sacrifices?|stops? using) (?P<detail>.+)[.!]$", re.IGNORECASE)
_DAMAGE = r"miss(?:es)?|scratch(?:es)?|graze[sd]?|hits?|injures?|wounds?|mauls?|decimates?|devastates?|maims?|mutilates?|disembowels?|dismembers?|massacres?|mangles?|demolish(?:es)?|obliterates?|annihilates?|eradicates?|destroys?|does? UNSPEAKABLE things to"
_COMBAT = re.compile(r"^(?P<actor>.+?) (?:[*=<> ]*)(?P<action>" + _DAMAGE + r")(?:[*=<> ]*) (?P<target>.+?)[.!]$", re.IGNORECASE)
_OUTCOME = re.compile(r"^You receive [+-]?\d+ experience points\.$|^.+ is DEAD!!$|^They're not here\.$")
_NEGATIVE = re.compile(r"\bcannot\b|\bcan't\b|\bdoesn't\b|\bdon't\b|\bcouldn't\b|\bdo not\b|\bnot enough\b|\bunable\b|\bfail(?:ed)? to\b", re.IGNORECASE)


class GameEventObservation:
    """Classify every frame line, retaining unknown text without inventing facts.

    Display names cannot prove identity or enumerate all free-form socials.
    Those lines remain explicit unclassified evidence for later interpretation.
    """

    def __init__(self, memory, knowledge):
        self.memory = memory
        self.knowledge = knowledge

    def evaluate(self, lines):
        events = []
        snapshot = any(line.strip().lower().startswith("obvious exits") for line in lines)
        actors = sorted({being.name for being in self.memory.current_beings()} | {player.name for player in self.knowledge.players.values()}, key=len, reverse=True)
        for index, line in enumerate(lines):
            text = line.strip()
            event = {"index": index, "kind": "room_output" if snapshot else "unclassified", "text": line}
            if not text:
                event["kind"] = "blank"
            elif (match := _SPEECH.fullmatch(text)) is not None:
                event.update(kind="utterance", **match.groupdict())
            elif _NEGATIVE.search(text):
                event["kind"] = "command_output"
            elif text in _ENVIRONMENT or text.startswith("The sky is ") and " and " in text:
                event["kind"] = "environment"
            elif (match := _ARRIVAL.fullmatch(text)) is not None:
                event.update(kind="arrival", **match.groupdict())
            elif (match := _DEPARTURE.fullmatch(text)) is not None:
                event.update(kind="departure", **match.groupdict())
            elif (match := _EXCHANGE.fullmatch(text)) is not None:
                event.update(kind="exchange", **match.groupdict())
            elif (match := _COMBAT.fullmatch(text)) is not None:
                event.update(kind="combat", **match.groupdict())
            elif _OUTCOME.fullmatch(text):
                event["kind"] = "outcome"
            elif " is here" in text:
                event["kind"] = "presence"
            elif not snapshot:
                actor = next((name for name in actors if text.casefold().startswith(name.casefold() + " ")), None)
                if actor is not None and re.match(r"(?:smiles?|laughs?|grins?|nods?|waves?|bows?|chuckles?|sighs?|cheers?|dances?|hugs?|kisses?)\b", text[len(actor):].strip(), re.IGNORECASE):
                    event.update(kind="social", actor=actor, message=text[len(actor):].strip())
            events.append(event)
        # A later complete room listing supersedes earlier presence/item changes.
        start = next((event["index"] for event in events if event["kind"] == "room_output" and event["text"].strip()), None)
        for event in events:
            event["superseded_by_room"] = start is not None and event["index"] < start and event["kind"] in {"arrival", "departure", "exchange", "combat", "outcome", "presence"}
        return events

    def apply(self, events):
        session = self.memory.session
        visit = session.room
        for event in events:
            event["room_id"] = visit.room_id
            if event["superseded_by_room"]:
                continue
            kind = event["kind"]
            if kind in {"arrival", "departure"}:
                name = event["actor"]
                matches = [being for being in self.memory.current_beings() if being.name.casefold() == name.casefold()]
                if kind == "departure" and len(matches) == 1:
                    visit.remove_occupant(matches[0].being_id)
                    event["being_id"] = matches[0].being_id
                    session.combat.retain_present(set(visit.occupant_ids))
                    if not session.combat.engaged and not session.combat.has_uninvited_threat():
                        session.combat.leave_fight()
                elif kind == "arrival" and visit.current:
                    # Each arrival is a new encounter, even when names are identical.
                    players = [player for player in self.knowledge.players.values() if player.name.casefold() == name.casefold()]
                    known = self.memory.beings_named(name)
                    kinds = {being.kind for being in known}
                    being_kind = "player" if players else next(iter(kinds)) if len(kinds) == 1 else None
                    if being_kind is not None:
                        remember = getattr(self.memory, "remember_" + being_kind)
                        being = remember(name, room_name=visit.name, room_id=visit.room_id, being_id="Being-" + uuid4().hex)
                        visit.occupant_ids.append(being.being_id)
                        event["being_id"] = being.being_id
                visit.invalidate_presence()
            elif kind == "exchange":
                session.intent.gear_invalidated_at = len(session.evidence.records)
                if event["action"].lower() in {"get", "gets", "drop", "drops", "put", "puts", "sacrifice", "sacrifices", "donate", "donates"}:
                    visit.invalidate_presence()
                    # Changed object order invalidates every transient N.keyword selector.
                    room = self.memory.room_by_id(visit.room_id)
                    if room is not None:
                        for item in room.items:
                            item.observation_index = None
            elif kind == "combat":
                visit.fresh.clear()
                actor = event["actor"].partition("'s ")[0]
                target = event["target"]
                if target.casefold() == "you":
                    kind = "player" if any(player.name.casefold() == actor.casefold() for player in self.knowledge.players.values()) else None
                    being = observe_line(self.memory, actor + " is here, fighting YOU!", room_name=visit.name, kind=kind)
                    if being is not None:
                        session.combat.note_threat(being.being_id)
                elif actor.casefold() == "you" or actor.casefold().startswith("your "):
                    session.combat.fighting = True
                else:
                    # Bystander combat is not proof that this player is fighting.
                    visit.invalidate_presence()
