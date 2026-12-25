import re

from som_agentic_player.play.GameplayProposal import GameplayProposal
from som_agentic_player.km.KmSyntax import frame
from som_agentic_player.km.WorldFrameNames import WorldFrameNames


class KnowledgeGameplay:
    """Reduce fresh conclusions to one locally supported action, never a queued plan."""

    def __init__(self, memory, knowledge):
        self.memory = memory
        self.knowledge = knowledge

    def choose(self, goal):
        session = self.memory.session
        intent = session.intent
        if not session.room.current or session.combat.fighting:
            return None
        if intent.wanted_item_ids:
            proposal = self._gear(goal)
            if proposal is not None:
                return proposal
        if intent.destination_id:
            if intent.destination_id == session.room.room_id:
                intent.destination_id = ""
                return GameplayProposal()
            return self._route(intent.destination_id)
        # Search only after local survey: remembered locations never become targets.
        if goal is None or not session.room.presence_complete or any(being.kind in {"mobile", "npc"} for being in self.memory.current_beings()):
            return None
        if not any(record.kind == "experience" and record.payload.get("encounter_id") for record in session.evidence.records):
            return None
        result = self.knowledge.mobile_destination(session.room.room_id, goal)
        if result.status != "value" or not self.knowledge.is_current(result):
            return None
        target = result.value
        if target.encounter_frame in intent.investigated:
            return None
        destination = self._room_id(target.room_frame, result)
        if not destination:
            return GameplayProposal()
        if destination == session.room.room_id:
            return GameplayProposal("look", (result,), target.encounter_frame)
        return self._route(destination, (result,), target.encounter_frame)

    def _room_id(self, reference, result):
        player = result.request.player_name
        names = WorldFrameNames.from_memory(player, self.memory)
        return next((room.room_id for room in self.memory.rooms() if reference in {names.room(room.room_id), frame(player, "room", room.room_id)}), "")

    def room_id(self, reference, result):
        return self._room_id(reference, result)

    def route_to(self, destination, conclusions=()):
        return self._route(destination, conclusions)

    def _route(self, destination, conclusions=(), investigation_id=""):
        session = self.memory.session
        route = self.knowledge.route(session.room.room_id, destination)
        if route.status != "value" or not self.knowledge.is_current(route) or not route.value.steps:
            return GameplayProposal()
        danger = self.knowledge.aggression(session.room.room_id, destination)
        # An explicit empty assessment describes known wanderers only, never universal safety.
        if danger.status != "empty" or not self.knowledge.is_current(danger) or danger.value.route != tuple(step.frame for step in route.value.steps):
            return GameplayProposal()
        first = route.value.steps[0]
        names = WorldFrameNames.from_memory(route.request.player_name, self.memory)
        room = self.memory.room_by_id(session.room.room_id)
        if room is None or first.direction not in session.room.exits:
            return GameplayProposal()
        for edge in room.exit_records:
            identity_matches = any(first.frame in {names.exit(record.observation_id, edge.exit_id, edge.direction, room.room_id), frame(route.request.player_name, "exit", record.observation_id + ":" + edge.exit_id)} for record in session.evidence.records)
            if not identity_matches or not edge.active or edge.direction != first.direction or edge.requires_open is not False or edge.requires_unlock is not False or first.requires_open is not False or first.requires_unlock is not False:
                continue
            if edge.destination_id is None or first.destination_frame not in {names.room(edge.destination_id), frame(route.request.player_name, "room", edge.destination_id)}:
                continue
            return GameplayProposal(first.direction, conclusions + (route, danger), investigation_id)
        return GameplayProposal()

    def _gear(self, goal):
        session = self.memory.session
        intent = session.intent
        result = self.knowledge.gear_recovery(intent.wanted_item_ids, risk=goal.risk if goal is not None else "cautious", reserve=intent.reserve)
        if result.status not in {"planned", "complete"} or not self.knowledge.is_current(result):
            return GameplayProposal()
        states = [record for record in session.evidence.records if record.kind == "gear_state" and record.source == "server" and record.sequence > intent.gear_invalidated_at]
        if not states:
            return GameplayProposal()
        state = states[-1].payload
        if state.get("confirmed") is not True or state.get("room_id") != session.room.room_id or state.get("level") != session.progress.level:
            return GameplayProposal()
        owned = state.get("owned", [])
        if result.status == "complete":
            equipped = state.get("equipped")
            if not isinstance(owned, list) or not isinstance(equipped, list) or any(not isinstance(piece, dict) or not isinstance(piece.get("item_id"), str) for piece in owned) or any(not isinstance(identifier, str) for identifier in equipped):
                return GameplayProposal()
            if intent.complete_gear_recovery([piece["item_id"] for piece in owned], equipped):
                self.memory.checkpoint()
                return None
            return GameplayProposal()
        step = result.value.strategy[0]
        player = result.request.player_name
        piece = next((piece for piece in owned if frame(player, "gear", piece["item_id"]) == step.item_frame), None)
        if step.kind == "equip":
            if piece is None or piece.get("usable") is not True or piece["item_id"] in state.get("equipped", []):
                return GameplayProposal()
            keyword = self._keyword(piece, owned)
            return GameplayProposal("wear " + keyword, (result,)) if keyword else GameplayProposal()
        sources = [record for record in session.evidence.records if record.kind == "gear_sources" and record.source == "server" and record.sequence > intent.gear_invalidated_at]
        if not sources:
            return GameplayProposal()
        record = sources[-1]
        source = next((row for row in record.payload.get("sources", []) if frame(player, "gear-source", record.observation_id + ":" + row["source_id"]) == step.source_frame), None)
        if source is None:
            return GameplayProposal()
        if step.kind == "travel":
            return self._route(source["room_id"], (result,))
        if source.get("room_id") != session.room.room_id or any(source.get(key) is not True for key in ("available", "accessible", "permitted")):
            return GameplayProposal()
        if any(identifier not in {piece["item_id"] for piece in owned} for identifier in source.get("requires", [])):
            return GameplayProposal()
        piece = source["item"]
        if frame(player, "gear", piece["item_id"]) != step.item_frame:
            return GameplayProposal()
        if step.kind == "take" and source.get("kind") == "room":
            room = self.memory.room_by_id(session.room.room_id)
            selector = room.item_selector(piece["item_id"], piece.get("keyword", "")) if room is not None and session.room.presence_complete else ""
            return GameplayProposal("get " + selector, (result,)) if selector else GameplayProposal()
        keyword = self._keyword(piece, [row["item"] for row in record.payload["sources"]])
        if not keyword:
            return GameplayProposal()
        if step.kind == "buy" and source.get("kind") == "shop":
            holder = self.memory.being_by_id(source.get("holder_id", ""))
            price = source.get("price")
            coins = state.get("coins")
            if holder is not None and holder.kind in {"mobile", "npc"} and holder in self.memory.current_beings() and sum(being.kind in {"mobile", "npc"} for being in self.memory.current_beings()) == 1 and type(price) is int and type(coins) is int and price >= 0 and price == step.cost and coins - price >= intent.reserve:
                return GameplayProposal("buy " + keyword, (result,))
        # Loot/combat projections remain proposals until holder identity and authorization are observed.
        return GameplayProposal()

    @staticmethod
    def _keyword(piece, pieces):
        keyword = piece.get("keyword", "")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", keyword) or sum(row.get("keyword", "").lower() == keyword.lower() for row in pieces) != 1:
            return ""
        return keyword
