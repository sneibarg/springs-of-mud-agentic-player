from dataclasses import dataclass

from som_agentic_player.km.KmReader import KmSymbol, parse_document
from som_agentic_player.km.KmSyntax import player_frame
from som_agentic_player.knowledge.AssertionValue import AssertionValue
from som_agentic_player.knowledge.SituationAssertion import SituationAssertion
from som_agentic_player.knowledge.SituationFrame import SituationFrame
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class PlayerSituation:
    player_name: str
    frames: tuple[SituationFrame, ...]

    @staticmethod
    def query(player_name: str) -> str:
        return f"(write-kb :situations (quote ({player_frame(player_name)})) :reset-kb nil :include-explanationsp nil)"

    @property
    def assertions(self) -> tuple[SituationAssertion, ...]:
        return tuple(assertion for frame in self.frames for assertion in frame.assertions)

    def frame(self, reference: str) -> SituationFrame | None:
        return next((frame for frame in self.frames if frame.reference == reference), None)

    @property
    def bootstrap_complete(self) -> bool:
        root = self.frame(player_frame(self.player_name))
        marker = root.scalar("som-bootstrap") if root is not None else None
        return marker is not None and marker.kind == "symbol" and marker.value == "t"

    @classmethod
    def from_text(cls, player_name: str, text: str) -> "PlayerSituation":
        target = player_frame(player_name)
        frames = {}
        for form in parse_document(text):
            if not isinstance(form, tuple) or not form or form[0] != KmSymbol("in-situation"):
                continue
            if len(form) != 3 or not isinstance(form[1], KmSymbol):
                raise ValueError("Malformed situation wrapper")
            if form[1] != target:
                raise ValueError("Assertion dump contains another player's situation")
            body = form[2]
            if not isinstance(body, tuple) or len(body) < 2:
                raise ValueError("Malformed situation assertion")
            member = body[0] == KmSymbol("every")
            subject, operation, *slots = body[1:] if member else body
            if not isinstance(subject, KmSymbol) or not isinstance(operation, KmSymbol) or operation not in {"has", "has-definition"}:
                raise ValueError("Unsupported situation assertion form")
            facet = ("member_" if member else "own_") + ("definition" if operation == "has-definition" else "properties")
            assertions = frames.setdefault(str(subject), {})
            for slot in slots:
                if not isinstance(slot, tuple) or len(slot) != 2 or not isinstance(slot[0], KmSymbol) or not isinstance(slot[1], tuple):
                    raise ValueError("Malformed assertion slot")
                assertion = SituationAssertion(str(target), str(subject), str(slot[0]), tuple(AssertionValue.from_km(value) for value in slot[1]), facet)
                key = (facet, str(slot[0]))
                if key in assertions and assertions[key] != assertion:
                    raise ValueError("Conflicting duplicate assertion slot")
                assertions[key] = assertion
        return cls(target[1:], tuple(SituationFrame(reference, tuple(assertions.values())) for reference, assertions in frames.items()))

    @classmethod
    def from_json(cls, data: dict) -> "PlayerSituation":
        payload = SharedUtil.snake_tree(data)
        return cls(player_frame(payload["player_name"])[1:], tuple(SituationFrame.from_json(item) for item in payload["frames"]))
