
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
_OUTLOOK_RANK = {"safe": 0, "even": 1, "risky": 2, "fatal": 3}
_PACE = {"behind", "ahead", "on", "open", "sampling"}
_PACE_QUERY = "(the som-pace of *View)"
_QUERIES = ("(the som-notch of *View)", "(the som-cooldown-next of *View)", "(the som-licensed-rule of *View)", "(the som-attempts of (the som-licensed-directive of *View))")


@dataclass(frozen=True)
class MobileReading:
    """One mobile offered to a level question."""

    name: str
    outlook: str = ""
    fresh: bool = False


@dataclass(frozen=True)
class LevelDecision:
    notch: str
    cooldown: int | None
    rule: int | None
    attempts: tuple[LevelAttempt, ...]
    pace: str = ""


class LevelQuestion:
    """The KM text for one level-goal question, and the reads taken from its answer.

    Every question owns fresh goal, progress, view, and mobile frames. The caller
    evaluates them inside its player situation or an isolated baseline session. A player is not a reading.
    A stale consider is passed with no outlook, so the library surveys it.
    The reading sequence is safe, then even, then risky, then fatal, then a reading
    with no fresh outlook. The same group breaks by lowercase name. The library
    takes the first eligible reading in that sequence.
    A room that has produced a kill projects som-repop-room. Every question also reads som-pace.
    """

    def __init__(self, goal: LevelGoal, clock: PlayClock, readings: list[MobileReading], exits: list[str], *, areas_known: bool, flee_hp: int, combat: CombatState | None = None, request: InferenceRequest | None = None, repop_room: bool = False):
        self.request = request or InferenceRequest.create()
        if self.request.kind not in {"level", "mobile"}:
            raise ValueError("A level question requires a level request")
        self.goal = deepcopy(goal)
        self.clock = deepcopy(clock)
        self.combat = deepcopy(combat) if combat is not None else CombatState()
        self.readings = order_readings(readings)
        self.exits = list(exits)
        self.areas_known = areas_known
        self.flee_hp = flee_hp
        self.repop_room = repop_room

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
        budget = self.goal.minutes
        cooldown = self.clock.cooldown_steps
        if self.clock.death_cooldown_steps:
            # An expired budget can bypass the component's cooldown rule.
            ceiling, budget, cooldown = "cautious", 0, self.clock.death_cooldown_steps
        prior = _clamp(self.clock.prior_notch, ceiling)
        elapsed = 0 if self.clock.score_count == 0 else max(0, (self.clock.hours - self.clock.start_hours) * 60)
        clock_pairs = [("instance-of", "Som-Progress-Projection"), ("som-event", "view"), ("som-clock-kind", "level"), ("som-clock-target", str(self.goal.target_level)), ("som-start-level", str(self.clock.start_level)), ("som-start-fraction", "0"), ("som-level", str(self.clock.level)), ("som-exp-to-level", str(self.clock.exp_to_level)), ("som-exp-span", str(self.clock.exp_span)), ("som-elapsed-minutes", str(elapsed)), ("som-score-count", str(self.clock.score_count)), ("som-prior-notch", prior), ("som-cooldown-steps", str(cooldown)), ("som-saves", str(self.clock.saves)), ("som-score-steps", str(self.clock.score_steps)), ("som-flee-floor", str(self.flee_hp)), ("som-untried-exits", _seq(self.exits))]
        if self.areas_known:
            clock_pairs.append(("som-areas-known", "t"))
        if self.repop_room:
            clock_pairs.append(("som-repop-room", "t"))
        if self.combat.fighting:
            clock_pairs.append(("som-fighting", "t"))
        if self.combat.hit is not None:
            clock_pairs.append(("som-hit", str(self.combat.hit)))
        if self.combat.max_hit is not None:
            clock_pairs.append(("som-max-hit", str(self.combat.max_hit)))
        if self.combat.position:
            clock_pairs.append(("som-position", _token(self.combat.position)))
        clock_pairs.append(("som-reading", _seq(names)))
        frames.append(_has(request_frame(self.request, "Goal"), [("instance-of", "Som-Level-Goal"), ("som-target-level", str(self.goal.target_level)), ("som-risk-ceiling", ceiling), ("som-budget-minutes", str(budget))]))
        frames.append(_has(request_frame(self.request, "Clock"), clock_pairs))
        view = request_frame(self.request, "View")
        frames.append(_has(view, [("instance-of", "Som-Goal-View"), ("som-goal", request_frame(self.request, "Goal")), ("som-progress", request_frame(self.request, "Clock"))]))
        return frames + [query.replace("*View", view) for query in (_PACE_QUERY, *_QUERIES)]

    @staticmethod
    def read(results) -> LevelDecision:
        if len(results) < len(_QUERIES):
            raise ValueError("KM baseline did not return the level question")
        rows = list(results)
        tail = rows[-len(_QUERIES):]
        values = [km.value(answer) for answer in tail]
        pace = _pace(km.value(rows[-len(_QUERIES) - 1])) if len(rows) > len(_QUERIES) else ""
        return LevelDecision(notch=km.text(values[0], optional=True) or "", cooldown=km.integer(values[1], optional=True), rule=km.integer(values[2], optional=True), attempts=tuple(_attempts(values[3])), pace=pace)


def order_readings(readings: list[MobileReading]) -> list[MobileReading]:
    """Safe, then even, then risky, then fatal. A reading with no fresh outlook follows. The same group breaks by lowercase name."""
    return sorted(readings, key=_reading_key)


def _reading_key(reading: MobileReading) -> tuple[int, str]:
    outlook = reading.outlook if reading.fresh and reading.outlook in _OUTLOOK_RANK else ""
    return (_OUTLOOK_RANK.get(outlook, len(_OUTLOOK_RANK)), reading.name.lower())


def clamp_notch(prior: str, ceiling: str) -> str:
    return _clamp(prior, ceiling)


def _pace(node) -> str:
    return node if isinstance(node, str) and node in _PACE else ""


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
