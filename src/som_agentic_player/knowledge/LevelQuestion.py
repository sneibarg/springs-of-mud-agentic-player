
from dataclasses import dataclass
from copy import deepcopy

from som_agentic_player.memory.InferenceRequest import InferenceRequest

from som_agentic_player.memory.CombatState import CombatState
from som_agentic_player.memory.PlayClock import PlayClock
from som_agentic_player.km.KmSyntax import reading_frame, request_frame, token as _token
from som_agentic_player.km import KmReader as km
from som_agentic_player.knowledge.LevelAttempt import LevelAttempt
from som_agentic_player.knowledge.LevelGoal import LevelGoal


_RANKS = {"cautious": 0, "steady": 1, "bold": 2}
_QUERIES = ("(the som-notch of *View)", "(the som-cooldown-next of *View)", "(the som-licensed-rule of *View)", "(the som-attempts of (the som-licensed-directive of *View))")


@dataclass(frozen=True)
class MobileReading:
    """One mobile the caller has already ordered for this question."""

    name: str
    outlook: str = ""
    fresh: bool = False


@dataclass(frozen=True)
class LevelDecision:
    notch: str
    cooldown: int | None
    rule: int | None
    attempts: tuple[LevelAttempt, ...]


class LevelQuestion:
    """The KM text for one level-goal question, and the reads taken from its answer.

    Every question owns fresh goal, progress, view, and mobile frames. The caller
    evaluates them inside its player situation or an isolated baseline session. A player is not a reading.
    A stale consider is passed with no outlook, so the library surveys it.
    """

    def __init__(self, goal: LevelGoal, clock: PlayClock, readings: list[MobileReading], exits: list[str], *, areas_known: bool, flee_hp: int, combat: CombatState | None = None, request: InferenceRequest | None = None):
        self.request = request or InferenceRequest.create()
        if self.request.kind not in {"level", "mobile"}:
            raise ValueError("A level question requires a level request")
        self.goal = deepcopy(goal)
        self.clock = deepcopy(clock)
        self.combat = deepcopy(combat) if combat is not None else CombatState()
        self.readings = list(readings)
        self.exits = list(exits)
        self.areas_known = areas_known
        self.flee_hp = flee_hp

    def expressions(self) -> list[str]:
        frames = []
        names = []
        for index, reading in enumerate(self.readings, start=1):
            frame = reading_frame(self.request, reading.name, index)
            names.append(frame)
            pairs = [("instance-of", "Som-Mobile-Reading"), ("som-mobile-name", _token(reading.name))]
            fresh = reading.fresh and reading.outlook in {"safe", "even", "risky", "fatal"}
            pairs.extend([("som-player", "f"), ("som-fresh", "t" if fresh else "f")])
            if fresh:
                pairs.append(("som-outlook", reading.outlook))
            frames.append(_has(frame, pairs))
        ceiling = self.goal.risk if self.goal.risk in _RANKS else "steady"
        prior = _clamp(self.clock.prior_notch, ceiling)
        elapsed = 0 if self.clock.score_count == 0 else max(0, (self.clock.hours - self.clock.start_hours) * 60)
        clock_pairs = [("instance-of", "Som-Progress-Projection"), ("som-event", "view"), ("som-clock-kind", "level"), ("som-clock-target", str(self.goal.target_level)), ("som-start-level", str(self.clock.start_level)), ("som-start-fraction", "0"), ("som-level", str(self.clock.level)), ("som-exp-to-level", str(self.clock.exp_to_level)), ("som-exp-span", str(self.clock.exp_span)), ("som-elapsed-minutes", str(elapsed)), ("som-score-count", str(self.clock.score_count)), ("som-prior-notch", prior), ("som-cooldown-steps", str(self.clock.cooldown_steps)), ("som-saves", str(self.clock.saves)), ("som-score-steps", str(self.clock.score_steps)), ("som-flee-floor", str(self.flee_hp)), ("som-untried-exits", _seq(self.exits))]
        if self.areas_known:
            clock_pairs.append(("som-areas-known", "t"))
        if self.combat.fighting:
            clock_pairs.append(("som-fighting", "t"))
        if self.combat.hit is not None:
            clock_pairs.append(("som-hit", str(self.combat.hit)))
        if self.combat.max_hit is not None:
            clock_pairs.append(("som-max-hit", str(self.combat.max_hit)))
        if self.combat.position:
            clock_pairs.append(("som-position", _token(self.combat.position)))
        clock_pairs.append(("som-reading", _seq(names)))
        frames.append(_has(request_frame(self.request, "Goal"), [("instance-of", "Som-Level-Goal"), ("som-target-level", str(self.goal.target_level)), ("som-risk-ceiling", ceiling), ("som-budget-minutes", str(self.goal.minutes))]))
        frames.append(_has(request_frame(self.request, "Clock"), clock_pairs))
        view = request_frame(self.request, "View")
        frames.append(_has(view, [("instance-of", "Som-Goal-View"), ("som-goal", request_frame(self.request, "Goal")), ("som-progress", request_frame(self.request, "Clock"))]))
        return frames + [query.replace("*View", view) for query in _QUERIES]

    @staticmethod
    def read(results) -> LevelDecision:
        if len(results) < len(_QUERIES):
            raise ValueError("KM baseline did not return the level question")
        tail = list(results)[-len(_QUERIES):]
        values = [km.value(answer) for answer in tail]
        return LevelDecision(notch=km.text(values[0], optional=True) or "", cooldown=km.integer(values[1], optional=True), rule=km.integer(values[2], optional=True), attempts=tuple(_attempts(values[3])))


def clamp_notch(prior: str, ceiling: str) -> str:
    return _clamp(prior, ceiling)


def _clamp(prior: str, ceiling: str) -> str:
    stored = prior if prior in _RANKS else "cautious"
    limit = ceiling if ceiling in _RANKS else "steady"
    if _RANKS[stored] > _RANKS[limit]:
        return limit
    return stored


def _has(frame: str, pairs: list[tuple[str, str]]) -> str:
    body = " ".join(f"({slot} ({value}))" for slot, value in pairs)
    return f"({frame} has {body})"


def _seq(items: list[str]) -> str:
    if not items:
        return "(:seq)"
    return "(:seq " + " ".join(_token(item) if not item.startswith("*") else item for item in items) + ")"



def _attempts(node) -> list[LevelAttempt]:
    if node is None:
        return []
    values = (node,) if km.tagged(node, ":args") else km.sequence(node)
    result = []
    for value in values:
        role, category, verb, argument = km.row(value, 4)
        result.append(LevelAttempt(role=km.text(role), category=km.text(category), verb=km.text(verb), argument=km.text(argument)))
    return result
