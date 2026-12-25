from dataclasses import asdict, dataclass

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class WealthItem:
    """An observed owned asset or group; its identity is never a sale command."""

    item_id: str
    name: str
    quantity: int = 1
    kind: str = "unknown"
    gemstone_type: str = ""
    aliases: tuple[str, ...] | None = None
    equipped: bool | None = None
    retained: bool | None = None
    surplus: bool | None = None
    accessible: bool = True
    sellable: bool | None = None
    quoted_silver: int | None = None
    buyer_id: str = ""
    source_id: str = ""
    quote_source_id: str = ""

    def __post_init__(self):
        if any(not isinstance(value, str) for value in (self.item_id, self.name, self.gemstone_type, self.buyer_id, self.source_id, self.quote_source_id)) or not self.item_id or not self.name.strip() or type(self.quantity) is not int or self.quantity < 1 or self.kind not in {"unknown", "gem", "gear", "other"}:
            raise ValueError("Invalid wealth asset identity, quantity, or kind")
        if self.kind == "gem" and not self.gemstone_type.strip() or self.kind != "gem" and self.gemstone_type:
            raise ValueError("Gemstone assets require their observed type")
        if any(value is not None and type(value) is not bool for value in (self.equipped, self.retained, self.surplus, self.sellable)) or type(self.accessible) is not bool or self.quoted_silver is not None and (type(self.quoted_silver) is not int or self.quoted_silver < 0):
            raise ValueError("Invalid wealth asset assessment")
        if self.aliases is not None and (not isinstance(self.aliases, tuple) or not self.aliases or any(not isinstance(word, str) or not word or len(word.split()) != 1 for word in self.aliases)):
            raise ValueError("Asset aliases must be a complete tuple of words")
        if self.surplus is True and (self.kind != "gear" or self.equipped is not False or self.retained is not False):
            raise ValueError("Surplus gear must be explicitly unworn and unretained")

    @property
    def sale_candidate(self):
        return self.accessible and self.equipped is False and self.retained is not True and self.sellable is True and (self.kind == "gem" or self.kind == "gear" and self.surplus is True)

    def to_review(self):
        return asdict(self)

    @classmethod
    def from_json(cls, data):
        payload = SharedUtil.snake_tree(data)
        aliases = payload.get("aliases")
        if aliases is not None:
            if not isinstance(aliases, (list, tuple)):
                raise ValueError("Asset aliases must be a sequence")
            payload["aliases"] = tuple(aliases)
        return cls(**payload)
