from som_agentic_player.km import KmReader as km
from som_agentic_player.knowledge.AggressionAssessment import AggressionAssessment
from som_agentic_player.knowledge.AreaChoice import AreaChoice
from som_agentic_player.knowledge.CommandFact import CommandFact
from som_agentic_player.knowledge.GearRecovery import GearRecovery
from som_agentic_player.knowledge.GearStep import GearStep
from som_agentic_player.knowledge.MobileDestination import MobileDestination
from som_agentic_player.knowledge.RoutePlan import RoutePlan
from som_agentic_player.knowledge.RouteStep import RouteStep
from som_agentic_player.knowledge.ProvisionSupply import ProvisionSupply
from som_agentic_player.memory.ProvisionSource import ProvisionSource


def provisions(answers):
    if len(answers) < 10:
        raise ValueError("Incomplete provision answer batch")
    values = list(map(km.value, answers[-10:]))
    indexes = [references(node) for node in values[:3]]
    identifiers = [identifier for ids in indexes for identifier in ids or ()]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("Provision indexes contain duplicate or conflicting identities")
    sources = []
    for kind, ids, projected, size in zip(("shop", "food", "drink"), indexes, values[3:6], (5, 3, 6)):
        projected = km.sequence(projected)
        if projected is None:
            if ids:
                raise ValueError("Missing provision source rows")
            projected = ()
        actual = []
        for node in projected:
            row = km.row(node, size)
            identifier = km.reference(row[0])
            name = km.text(row[1], optional=True) or ""
            actual.append(identifier)
            # Incomplete names remain inspectable as gaps, but cannot license use.
            if not name.strip():
                name = identifier
            if kind == "shop":
                vessels = km.sequence(row[4])
                source = ProvisionSource(identifier, kind, name, room_id=km.reference(row[2], optional=True) or "", keeper_id=km.reference(row[3], optional=True) or "", vessels=None if vessels is None else tuple(km.text(value) for value in vessels))
            elif kind == "food":
                source = ProvisionSource(identifier, kind, name, shop_id=km.reference(row[2], optional=True) or "")
            else:
                means = km.text(row[2], optional=True) or ""
                source = ProvisionSource(identifier, kind, name, means=means, shop_id=km.reference(row[3], optional=True) or "", room_id=km.reference(row[4], optional=True) or "", vessel=km.text(row[5], optional=True) or "")
            sources.append(source)
        if tuple(actual) != (ids or ()):
            raise ValueError("Provision source membership/order changed")
    conclusions = [references(node) for node in values[6:]]
    if any(value is None for value in conclusions):
        return "nil", None
    shops, foods, drinks = (set(ids or ()) for ids in indexes)
    if not set(conclusions[0]).issubset(shops) or not set(conclusions[1]).issubset(foods) or not set(conclusions[2]).issubset(drinks) or not set(conclusions[3]).issubset(shops | foods | drinks):
        raise ValueError("Provision conclusion is outside the indexed sources")
    supply = ProvisionSupply(tuple(sources), *conclusions, tuple(ids is not None for ids in indexes))
    return ("value" if supply.food or supply.drink else "incomplete" if supply.needs_evidence else "empty"), supply


def references(node):
    values = km.sequence(node)
    return tuple(km.reference(item) for item in values) if values is not None else None


def commands(answers):
    index, projected = map(km.value, answers[-2:])
    ids = references(index)
    if ids is None:
        return "nil", None
    values = km.sequence(projected)
    if values is None:
        if ids:
            raise ValueError("Command projection is missing indexed rows")
        values = ()
    result = []
    for item in values:
        identifier, name, category, help_text, allowed = km.row(item, 5)
        result.append(CommandFact(km.reference(identifier), km.text(name), km.text(category, optional=True), km.text(help_text, optional=True), km.boolean(allowed)))
    if tuple(row.frame for row in result) != ids:
        raise ValueError("Command projection membership/order changed")
    return "value" if result else "empty", tuple(result)


def area(answers):
    index, fitting, selected = map(km.value, answers[-3:])
    ids = references(index)
    candidates = references(fitting)
    if selected is None:
        return ("empty" if ids == () or candidates == () else "nil"), None
    identifier, name, low, high = km.row(selected, 4)
    if identifier is None:
        return ("empty" if ids == () or candidates == () else "nil"), None
    identifier = km.reference(identifier)
    if ids is None or candidates is None or identifier not in ids or identifier not in candidates:
        raise ValueError("Selected area is outside the query candidates")
    return "value", AreaChoice(identifier, km.text(name, optional=True), km.integer(low, optional=True), km.integer(high, optional=True))


def route(answers):
    exits, projected = map(km.value, answers[-2:])
    ids = references(exits)
    if ids is None:
        return "nil", None
    values = km.sequence(projected)
    if values is None:
        values = () if not ids else None
    if values is None:
        raise ValueError("Route details are missing")
    result = []
    for item in values:
        identifier, direction, destination, opened, unlocked = km.row(item, 5)
        direction = km.text(direction)
        if direction not in {"north", "south", "east", "west", "up", "down"}:
            raise ValueError("Unknown route direction")
        result.append(RouteStep(km.reference(identifier), direction, km.reference(destination, optional=True), km.boolean(opened), km.boolean(unlocked)))
    if tuple(step.frame for step in result) != ids:
        raise ValueError("Route details do not match the route")
    return "value" if result else "empty", RoutePlan(tuple(result))


def mobile(answers):
    status, target, destination, route, needed = map(km.value, answers[-5:])
    state = km.text(status, optional=True)
    if state not in {None, "ready", "needs-goal", "needs-progress", "unsupported-goal", "incomplete", "stale", "met"}:
        raise ValueError("Unknown mobile search status")
    result = MobileDestination(state, km.reference(target, optional=True), km.reference(destination, optional=True), references(route), references(needed))
    if state == "met":
        return "complete", result
    if state != "ready":
        return state if state in {"stale", "unsupported-goal"} else "incomplete", result
    if result.encounter_frame is not None:
        if result.room_frame is None or result.route_frames is None:
            raise ValueError("Selected mobile has no supported destination/route")
        return "value", result
    return "incomplete" if result.evidence_needed else "nil", result


def aggression(answers):
    values = [references(km.value(answer)) for answer in answers[-4:]]
    result = AggressionAssessment(*values)
    if any(value is None for value in values):
        return "incomplete", result
    return "value" if result.wanderers else "empty", result


def gear(answers):
    status, strategy, projected, next_step, cost, final = map(km.value, answers[-6:])
    state = km.text(status, optional=True)
    if state is not None and state not in {"incomplete", "stale", "unsupported-goal", "inconsistent", "invalid", "needs-gear-evidence", "incompatible-goals", "blocked", "planned", "complete"}:
        raise ValueError("Unknown gear planning status")
    ids = references(strategy)
    rows = km.sequence(projected) if ids is not None else None
    if ids == () and rows is None:
        rows = ()
    steps = None
    if rows is not None:
        steps = []
        for item in rows:
            identifier, kind, piece, source, route, coins = km.row(item, 6)
            kind = km.text(kind, optional=True)
            if kind not in {"travel", "take", "buy", "loot", "defeat-loot", "equip"}:
                raise ValueError("Unknown proposed gear step")
            steps.append(GearStep(km.reference(identifier), kind, km.reference(piece, optional=True), km.reference(source, optional=True), references(route), km.integer(coins, optional=True)))
        steps = tuple(steps)
    if ids is not None and (steps is None or tuple(step.frame for step in steps) != ids):
        raise ValueError("Gear details differ from the strategy")
    following = km.reference(next_step, optional=True)
    if following is not None and (not steps or steps[0].frame != following):
        raise ValueError("Next gear step differs from the strategy")
    if state == "complete" and steps != ():
        raise ValueError("Completed gear recovery must have an explicit empty strategy")
    if state == "planned" and not steps:
        raise ValueError("Planned gear recovery has no proposed steps")
    return state or "nil", GearRecovery(state, steps, following, km.integer(cost, optional=True), km.reference(final, optional=True))
