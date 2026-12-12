import re

from som_agentic_player.text.OutputPatterns import match_output
from som_agentic_player.channel.CommandChannel import CommandChannel, is_prompt
from som_agentic_player.knowledge.WorldKnowledge import HelpTopic


_COMMAND_WIDTH = 12
_NO_HELP = "no help on that word"


class HelpReader:
    """Read the command list, then the help page for every command the server offered."""

    def read(self, channel: CommandChannel) -> list[HelpTopic]:
        return self.read_named(channel, parse_command_names(channel.exchange("commands")))

    @staticmethod
    def read_named(channel: CommandChannel, names: list[str]) -> list[HelpTopic]:
        return [parse_help(name, channel.exchange(f"help {name}")) for name in names]


def parse_command_names(lines: list[str]) -> list[str]:
    seen: set[str] = set()
    names: list[str] = []
    for line in lines:
        if is_prompt(line):
            continue
        tokens = line.split()
        if tokens and all(token.isupper() for token in tokens):
            continue
        cells = [line[index:index + _COMMAND_WIDTH] for index in range(0, len(line), _COMMAND_WIDTH)]
        fixed_columns = bool(cells) and all(cell.strip() and not re.search(r"\s", cell.strip()) and cell == f"{cell.strip():<{_COMMAND_WIDTH}}"[:len(cell)] for cell in cells)
        if fixed_columns:
            tokens = [cell.strip() for cell in cells]
        # Only server-shaped command rows can grant availability. Prose is not a row.
        if any(match_output("command_name", token.lower()) is None and not re.fullmatch(r"\W{1,2}", token) for token in tokens):
            continue
        if not fixed_columns and len(tokens) > 1 and len(re.split(r"\s{2,}|\t+", line.strip())) != len(tokens):
            continue
        for token in tokens:
            command = token.strip().lower()
            if match_output("command_name", command) is None or command in seen:
                continue
            seen.add(command)
            names.append(command)
    return names


def parse_help(command: str, lines: list[str]) -> HelpTopic:
    raw = "\n".join(lines)
    body = [line.strip() for line in lines if line.strip() and not is_prompt(line)]
    if not body or body[0].lower().startswith(_NO_HELP):
        return HelpTopic(command=command, keyword="", text="", raw=raw, missing=True)
    return HelpTopic(command=command, keyword=body[0], text="\n".join(body[1:]).strip(), raw=raw)
