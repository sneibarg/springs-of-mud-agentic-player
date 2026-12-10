from collections.abc import Mapping, Sequence

from som_agentic_player.text.OutputPatterns import OUTPUT_PATTERNS, lambda_match


class OutputFrame:
    """All rule matches for one complete prompt interval, in source order.

    Keep overlapping matches under separate rule names rather than merging
    captures. Context-sensitive consumers decide which matches are evidence.
    Patterns operate on stripped logical lines; original lines remain intact.
    """

    def __init__(self, lines: Sequence[str], *, patterns: Mapping | None = None):
        self.lines = tuple(lines)
        rules = dict(OUTPUT_PATTERNS if patterns is None else patterns)
        self.matches = tuple({name: captures for name, (pattern, flags, method) in rules.items() if (captures := lambda_match(pattern, line.strip(), flags=flags, method=method)) is not None} for line in self.lines)

    def to_review(self) -> list[dict]:
        return [{"index": index, "rules": {name: dict(captures) for name, captures in matches.items()}} for index, matches in enumerate(self.matches) if matches]
