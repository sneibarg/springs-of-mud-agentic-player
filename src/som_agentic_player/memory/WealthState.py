from collections import Counter
from dataclasses import dataclass, field
import json

from som_agentic_player.memory.WealthItem import WealthItem
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class WealthState:
    """Actual cash and observed noncash assets, with separate freshness and policy."""

    gold: int | None = None
    silver: int | None = None
    coins_current: bool = False
    coin_source_id: str = ""
    items: list[WealthItem] = field(default_factory=list)
    assets_current: bool = False
    inventory_complete: bool = False
    asset_source_id: str = ""
    retention_source_id: str = ""
    revision: int = 0

    @property
    def spendable_silver(self):
        return self.gold * 100 + self.silver if self.coins_current else None

    @property
    def gemstones(self):
        if not self.assets_current:
            return None
        counts = Counter()
        for item in self.items:
            if item.kind == "gem":
                counts[item.gemstone_type] += item.quantity
        return dict(counts)

    @property
    def sellable_gemstones(self):
        if not self.assets_current:
            return None
        counts = Counter()
        for item in self.items:
            if item.kind == "gem" and item.sale_candidate:
                counts[item.gemstone_type] += item.quantity
        return dict(counts)

    @property
    def surplus_gear(self):
        return tuple(item for item in self.items if item.kind == "gear" and item.surplus is True) if self.assets_current else ()

    @property
    def sale_candidates(self):
        return tuple(item for item in self.items if item.sale_candidate) if self.assets_current else ()

    def observe_coins(self, gold, silver, source_id):
        if any(type(value) is not int or value < 0 for value in (gold, silver)) or not isinstance(source_id, str) or not source_id:
            raise ValueError("Actual coin counts require nonnegative integers and provenance")
        self.gold, self.silver = gold, silver
        self.coins_current, self.coin_source_id = True, source_id
        self.revision += 1

    def observe_assets(self, items, source_id, *, complete=True):
        if not isinstance(items, (list, tuple)):
            raise ValueError("An asset census must be a sequence")
        entries = [WealthItem.from_json(item.to_review() if isinstance(item, WealthItem) else item) for item in items]
        if len({item.item_id for item in entries}) != len(entries) or not isinstance(source_id, str) or not source_id or type(complete) is not bool:
            raise ValueError("An asset census requires unique identities and provenance")
        self.items, self.asset_source_id = entries, source_id
        self.assets_current, self.inventory_complete = True, complete
        self.retention_source_id = ""
        self.revision += 1

    def assess_surplus(self, keep_item_ids, source_id):
        """The caller supplies an explicit retention policy, including wanted gear."""
        if not isinstance(keep_item_ids, (list, tuple, set, frozenset)):
            raise ValueError("Retained item identities must be a sequence")
        keep = set(keep_item_ids)
        if not self.assets_current or not isinstance(source_id, str) or not source_id or any(not isinstance(identifier, str) or not identifier for identifier in keep):
            raise ValueError("Surplus assessment requires current assets and a retention policy")
        for item in self.items:
            if item.kind == "gear":
                item.retained = item.item_id in keep or item.equipped is True
                item.surplus = False if item.retained else True if item.equipped is False else None
        self.retention_source_id = source_id
        self.revision += 1

    def resolve(self, selector):
        if not self.assets_current or not selector or len(selector.split()) != 1:
            return None
        for item in self.items:
            if item.aliases is None:
                return None
            if any(alias.casefold().startswith(selector.casefold()) for alias in item.aliases):
                return item if item.quantity == 1 and item.equipped is False and item.accessible else None
        return None

    def invalidate_quotes(self):
        changed = False
        for item in self.items:
            if item.sellable is not None or item.quoted_silver is not None:
                item.sellable, item.quoted_silver, item.buyer_id, item.quote_source_id = None, None, "", ""
                changed = True
        if changed:
            self.revision += 1

    def invalidate(self, *, coins=True, assets=True):
        if coins and self.coins_current or assets and self.assets_current:
            self.revision += 1
        if coins:
            self.coins_current = False
        if assets:
            self.assets_current = False
            self.inventory_complete = False
        self.invalidate_quotes()

    def context(self):
        return json.dumps(self.to_review(), sort_keys=True, separators=(",", ":"))

    def to_review(self):
        return {"gold": self.gold, "silver": self.silver, "coins_current": self.coins_current, "coin_source_id": self.coin_source_id, "items": [item.to_review() for item in self.items], "assets_current": self.assets_current, "inventory_complete": self.inventory_complete, "asset_source_id": self.asset_source_id, "retention_source_id": self.retention_source_id, "revision": self.revision, "spendable_silver": self.spendable_silver, "gemstones": self.gemstones, "sellable_gemstones": self.sellable_gemstones, "surplus_gear": [item.item_id for item in self.surplus_gear], "sale_candidates": [item.item_id for item in self.sale_candidates], "classification_complete": self.assets_current and all(item.kind != "unknown" for item in self.items), "unclassified_item_ids": [item.item_id for item in self.items if item.kind == "unknown"] if self.assets_current else []}

    @classmethod
    def from_json(cls, data):
        payload = SharedUtil.snake_tree(data)
        for key in ("spendable_silver", "gemstones", "sellable_gemstones", "surplus_gear", "sale_candidates", "classification_complete", "unclassified_item_ids"):
            payload.pop(key, None)
        entries = [WealthItem.from_json(item) for item in payload.pop("items", [])]
        state = cls(**payload, items=entries)
        if any(value is not None and (type(value) is not int or value < 0) for value in (state.gold, state.silver)) or any(type(value) is not bool for value in (state.coins_current, state.assets_current, state.inventory_complete)) or type(state.revision) is not int or state.revision < 0 or state.coins_current and (state.gold is None or state.silver is None) or len({item.item_id for item in entries}) != len(entries):
            raise ValueError("Invalid wealth state")
        if any(not isinstance(value, str) for value in (state.coin_source_id, state.asset_source_id, state.retention_source_id)):
            raise ValueError("Invalid wealth provenance")
        return state
