from uuid import uuid4

from som_agentic_player.text.OutputPatterns import match_output
from som_agentic_player.observe.MemoryObservation import observe_line
from som_agentic_player.observe.OutputFrame import OutputFrame
from som_agentic_player.observe.HealerReader import healer_menu_line, healer_menu_speaker
from som_agentic_player.observe.TrainingReader import training_reply_line


# Priority resolves semantic ambiguity; OutputFrame retains every overlapping match.
_EVENT_RULES = (("speech", "utterance"), ("social_catalog", "social"), ("negative", "command_output"), ("environment", "environment"), ("spell_notice", "command_output"), ("arrival", "arrival"), ("departure", "departure"), ("equipment_zap", "exchange"), ("exchange", "exchange"), ("combat", "combat"), ("outcome", "outcome"), ("furniture_presence", "presence"), ("presence", "presence"))


class GameEventObservation:
    """Classify every frame line, retaining unknown text without inventing facts.

    Display names cannot prove identity or enumerate all free-form socials.
    Those lines remain explicit unclassified evidence for later interpretation.
    """

    def __init__(self, memory, knowledge):
        self.memory = memory
        self.knowledge = knowledge

    def evaluate(self, lines, *, frame=None, command=""):
        frame = OutputFrame(lines) if frame is None else frame
        events = []
        snapshot = any(match_output("exit_header", line.strip()) is not None for line in lines)
        healer_menu = command == "heal" and bool(healer_menu_speaker(lines))
        actors = sorted({being.name for being in self.memory.current_beings()} | {player.name for player in self.knowledge.players.values()}, key=len, reverse=True)
        for index, line in enumerate(lines):
            text = line.strip()
            event = {"index": index, "kind": "room_output" if snapshot else "unclassified", "text": line}
            if not text:
                event["kind"] = "blank"
            elif snapshot and line.startswith("    "):
                # Room objects are indented by the server; their descriptions can contain action verbs.
                event["kind"] = "room_output"
            elif text == "You have been KILLED!!":
                event["kind"] = "player_death"
            elif command.startswith("consider ") and any(name.startswith("consider_") for name in frame.matches[index]):
                event["kind"] = "command_output"
            elif healer_menu and healer_menu_line(line):
                event["kind"] = "command_output"
            elif (command == "train" or command.startswith("train ") or command == "practice" or command.startswith("practice ")) and training_reply_line(line):
                event["kind"] = "command_output"
            elif command.startswith("value ") and "wealth_quote" in frame.matches[index]:
                event["kind"] = "command_output"
            elif command.startswith(("cast 'identify' ", "cast identify ")) and any(name in frame.matches[index] for name in ("provision_identify", "provision_liquid")):
                event["kind"] = "command_output"
            elif not snapshot and (speech := frame.matches[index].get("named_speech")) is not None and any(player.name.casefold() == speech["actor"].casefold() for player in self.knowledge.players.values()):
                event.update(kind="utterance", channel="immtalk", **speech)
            else:
                selected = next(((kind, frame.matches[index][name]) for name, kind in _EVENT_RULES if name in frame.matches[index]), None)
                if selected is not None:
                    kind, captures = selected
                    event.update(kind=kind, **(captures if kind != "presence" else {}))
                    if kind == "social":
                        actor = next((name for name in actors + ["You"] if text.casefold().startswith(name.casefold() + " ")), "")
                        event.update(actor=actor, message=text[len(actor):].strip())
            if event["kind"] == "unclassified" and not snapshot:
                actor = next((name for name in actors if text.casefold().startswith(name.casefold() + " ")), None)
                if actor is not None and match_output("social", text[len(actor):].strip()) is not None:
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
