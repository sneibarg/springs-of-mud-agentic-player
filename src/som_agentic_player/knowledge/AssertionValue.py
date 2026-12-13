from dataclasses import dataclass
from fractions import Fraction

from som_agentic_player.km.KmReader import KmSymbol
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class AssertionValue:
    """An inert KM value; symbol nil, quoted text, and an empty list stay distinct."""

    kind: str
    value: str | int | None = None
    items: tuple["AssertionValue", ...] = ()

    @classmethod
    def from_km(cls, value) -> "AssertionValue":
        if value is None:
            return cls("nil")
        if isinstance(value, KmSymbol):
            return cls("reference" if value.startswith(("*", "_")) else "symbol", str(value))
        if isinstance(value, str):
            return cls("text", value)
        if type(value) is int:
            return cls("integer", value)
        if isinstance(value, Fraction):
            return cls("rational", str(value))
        if isinstance(value, tuple):
            return cls("list", items=tuple(cls.from_km(item) for item in value))
        raise ValueError("Unsupported KM assertion value")

    @classmethod
    def from_json(cls, data: dict) -> "AssertionValue":
        payload = SharedUtil.snake_tree(data)
        kind = payload["kind"]
        value = payload.get("value")
        items = tuple(cls.from_json(item) for item in payload.get("items", ()))
        if kind not in {"nil", "reference", "symbol", "text", "integer", "rational", "list"} or kind == "integer" and type(value) is not int or kind in {"reference", "symbol", "text", "rational"} and not isinstance(value, str) or kind in {"nil", "list"} and value is not None or kind != "list" and items:
            raise ValueError("Invalid assertion value")
        return cls(kind, value, items)
