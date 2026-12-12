from dataclasses import dataclass, field

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class EvidenceReviewQueue:
    """Operator dispositions, separate from immutable evidence and KM acceptance."""

    reasons: dict[str, str] = field(default_factory=dict)
    discarded_ids: set[str] = field(default_factory=set)

    def add(self, identifier: str, reason: str) -> None:
        if not identifier or not isinstance(reason, str) or not reason.strip():
            raise ValueError("Review evidence requires an identity and reason")
        self.reasons.setdefault(identifier, reason)

    def active_ids(self) -> list[str]:
        return [identifier for identifier in self.reasons if identifier not in self.discarded_ids]

    def discard(self, identifiers) -> None:
        identifiers = set(identifiers)
        if not identifiers <= self.reasons.keys():
            raise ValueError("Only queued review evidence can be discarded")
        self.discarded_ids.update(identifiers)

    def to_review(self) -> dict:
        return {"reasons": dict(self.reasons), "discarded_ids": sorted(self.discarded_ids)}

    @classmethod
    def from_json(cls, data: dict) -> "EvidenceReviewQueue":
        data = SharedUtil.camel_to_snake_case(data)
        queue = cls()
        for identifier, reason in data.get("reasons", {}).items():
            queue.add(identifier, reason)
        queue.discard(data.get("discarded_ids", []))
        return queue
