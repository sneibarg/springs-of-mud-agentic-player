"""Narrow query projections; no situation dump or returned-frame interpolation."""

from som_agentic_player.evidence.KmGearEvidence import number
from som_agentic_player.knowledge.AggressionQuestion import AggressionQuestion
from som_agentic_player.km.KmSyntax import now_has, player_frame, request_frame
from som_agentic_player.knowledge.LevelQuestion import LevelQuestion
from som_agentic_player.knowledge.PreparedQuestion import PreparedQuestion
from som_agentic_player.knowledge.RegearQuestion import RegearQuestion
from som_agentic_player.knowledge.RouteQuestion import RouteQuestion
from som_agentic_player.km.WorldFrameNames import WorldFrameNames


def rows(sequence, slots):
    projected = f"(forall-seq ?row in {sequence} (:args ?row " + " ".join(f"(the {slot} of ?row)" for slot in slots) + "))"
    return f"(if (has-value {sequence}) then {projected} else nil)"


def commands(request):
    index = f"(the som-known-command of {player_frame(request.player_name)})"
    return PreparedQuestion(request, [index, rows(index, ("som-command-name", "som-command-category", "som-command-help", "som-command-allowed"))])


def provisions(request):
    view = request_frame(request, "ProvisionView")
    root = player_frame(request.player_name)
    indexes = [f"(the som-known-{kind} of {root})" for kind in ("shop", "food", "drink")]
    projections = [rows(indexes[0], ("som-shop-name", "som-shop-room", "som-shop-keeper", "som-shop-vessel")), rows(indexes[1], ("som-food-name", "som-supply-shop")), rows(indexes[2], ("som-drink-name", "som-drink-means", "som-supply-shop", "som-fountain-room", "som-drink-vessel"))]
    return PreparedQuestion(request, [now_has(view, [("instance-of", "Som-Provision-View")]), *indexes, *projections, *(f"(the {slot} of {view})" for slot in ("som-open-shop", "som-food-supply", "som-drink-supply", "som-provision-needs-evidence"))], query_start=1)


def area(request, level):
    projection = request_frame(request, "AreaProgress")
    view = request_frame(request, "AreaView")
    index = f"(the som-area of {player_frame(request.player_name)})"
    selected = f"(the som-optimal-area of {view})"
    assertions = [now_has(projection, [("instance-of", "Som-Progress-Projection"), ("som-level", number(level)), ("som-area", index)]), now_has(view, [("instance-of", "Som-Goal-View"), ("som-progress", projection)])]
    selected_row = f"(:args {selected} (the som-area-name of {selected}) (the som-level-low of {selected}) (the som-level-high of {selected}))"
    return PreparedQuestion(request, assertions + [index, f"(the som-fitting-area of {view})", f"(if (has-value {selected}) then {selected_row} else nil)"], query_start=len(assertions))


def route(request, origin, destination, *, names=None):
    base = RouteQuestion(origin, destination, request=request, names=names).expressions()[:-2]
    exits = f"(the som-route-exits of {request_frame(request, 'Route')})"
    return PreparedQuestion(request, base + [exits, rows(exits, ("som-exit-direction", "som-exit-to", "som-requires-open", "som-requires-unlock"))], query_start=len(base))


def aggression(request, origin, destination, *, names=None):
    return PreparedQuestion(request, AggressionQuestion(origin, destination, request=request, names=names).expressions(), query_start=1)


def mobile(request, origin, goal, progress, *, names=None):
    base = LevelQuestion(goal, progress, [], [], areas_known=False, flee_hp=20, request=request).expressions()[:-4]
    view = request_frame(request, "View")
    names = names if names is not None else WorldFrameNames(request.player_name)
    base.append(now_has(view, [("som-mobile-search-from", names.room(origin))]))
    return PreparedQuestion(request, base + [f"(the {slot} of {view})" for slot in ("som-mobile-search-status", "som-mobile-target", "som-mobile-destination", "som-mobile-route", "som-mobile-needs-evidence")], query_start=len(base))


def gear(request, wanted, **options):
    base = RegearQuestion(wanted, request=request, **options).expressions()[:-4]
    root = request_frame(request, "Regear")
    strategy = f"(the som-regear-strategy of {root})"
    return PreparedQuestion(request, base + [f"(the som-regear-status of {root})", strategy, rows(strategy, ("som-step-kind", "som-step-item", "som-step-source", "som-step-route", "som-step-cost")), f"(the som-regear-next-step of {root})", f"(the som-regear-cost of {root})", f"(the som-regear-final-state of {root})"], query_start=len(base))
