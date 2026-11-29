from dataclasses import dataclass, field
from uuid import uuid4

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class SessionItem:
    """A provisional item sighting; the look keyword is not its identity."""

    name: str
    line: str = ""
    source: str = ""
    item_id: str = field(default_factory=lambda: "Item-" + uuid4().hex)
    provisional: bool = True
    keyword_known: bool = True
    room_id: str = ""
    observation_index: int | None = None
    selector_keywords: list[str] | None = None

    def __post_init__(self) -> None:
        if self.observation_index is not None and (type(self.observation_index) is not int or self.observation_index < 0):
            raise ValueError("An item observation index must be a nonnegative integer")
        if self.selector_keywords is not None and (not isinstance(self.selector_keywords, list) or any(not isinstance(word, str) or not word or len(word.split()) != 1 or word != word.strip() for word in self.selector_keywords)):
            raise ValueError("Complete selector keywords must be a list of individual words")

    def matches_keyword(self, keyword: str) -> bool | None:
        """A known alias proves a match; only a complete alias set proves no match."""
        words = self.selector_keywords if self.selector_keywords is not None else self.name.split() if self.keyword_known else []
        if any(word.casefold().startswith(keyword.casefold()) for word in words):
            return True
        return False if self.selector_keywords is not None else None

    @classmethod
    def from_json(cls, data: dict) -> "SessionItem":
        return cls(**SharedUtil.snake_tree(data))
