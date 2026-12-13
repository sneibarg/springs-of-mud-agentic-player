from som_agentic_player.knowledge.WorldKnowledge import AreaRecord, HelpTopic
from som_agentic_player.memory.KnownCommand import KnownCommand


class SituationKnowledge:
    """Project descriptive caches while preserving every assertion on the typed situation."""

    def __init__(self, situation):
        self.situation = situation
        self.root = situation.frame("*" + situation.player_name)

    def indexed(self, slot):
        value = self.root.scalar(slot) if self.root is not None else None
        if value is None or value.kind == "nil":
            return ()
        if value.kind != "list" or not value.items or value.items[0].kind != "symbol" or value.items[0].value != ":seq":
            raise ValueError(f"Expected an assertion sequence for {slot}")
        result = []
        for item in value.items[1:]:
            frame = self.situation.frame(item.value) if item.kind == "reference" else None
            if frame is None:
                raise ValueError(f"Missing assertion frame for {slot}")
            if frame not in result:
                result.append(frame)
        return tuple(result)

    @staticmethod
    def text(frame, slot):
        value = frame.scalar(slot)
        if value is None or value.kind == "nil":
            return ""
        if value.kind not in {"text", "symbol"}:
            raise ValueError(f"Expected descriptive text for {slot}")
        return value.value

    def descriptions(self):
        indexed = self.indexed("som-known-command")
        commands = []
        help_topics = []
        names = set()
        for frame in (*indexed, *self.situation.frames):
            name = self.text(frame, "som-command-name")
            if not name:
                if frame in indexed:
                    raise ValueError("Indexed command has no name")
                continue
            command = KnownCommand(name, self.text(frame, "som-command-category"), self.text(frame, "som-command-help"))
            if command.name in names:
                continue
            names.add(command.name)
            commands.append(command)
            if command.help_text:
                help_topics.append(HelpTopic(command.name, command.name, command.help_text, ""))
        areas = []
        for frame in self.indexed("som-area"):
            name = self.text(frame, "som-area-name")
            if not name:
                raise ValueError("Indexed area has no name")
            low, high = frame.scalar("som-level-low"), frame.scalar("som-level-high")
            low = None if low is not None and low.kind == "nil" else low
            high = None if high is not None and high.kind == "nil" else high
            bounds = ""
            if low is not None and high is not None:
                if low.kind != "integer" or high.kind != "integer" or low.value > high.value:
                    raise ValueError("Invalid asserted area bounds")
                bounds = f"{low.value}-{high.value}"
            areas.append(AreaRecord(name, self.text(frame, "som-area-author"), bounds))
        return commands, help_topics, areas
