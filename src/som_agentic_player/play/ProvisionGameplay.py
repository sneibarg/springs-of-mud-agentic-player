import re
import time
from dataclasses import replace

from som_agentic_player.play.GameplayProposal import GameplayProposal
from som_agentic_player.observe.ProvisionReading import keeper, nested_report
from som_agentic_player.km.WorldFrameNames import WorldFrameNames


class ProvisionGameplay:
    """Inventory first, then one fresh source/route action; no executable plan queue."""

    def __init__(self, memory, knowledge, learned, *, clock=None):
        self.memory = memory
        self.knowledge = knowledge
        self.learned = learned
        self.clock = clock or time.monotonic
        self.retry_at = 0.0
        self.retry_inputs = None

    def _inputs(self):
        session = self.memory.session
        return (self.context(), self.knowledge.revision, session.room.to_review(), session.intent.reserve, len(session.evidence.records), len(session.evidence.accepted_ids))

    def context(self):
        return self.memory.session.provisions.context() + ":" + self.memory.session.wealth.context()

    def _proposal(self, command, conclusions=()):
        state = self.memory.session.provisions
        session = self.memory.session
        if not session.command_available(command.partition(" ")[0]) or state.tried(command, session.room) or command in state.blocked or state.uses.get(command, 0) >= 3:
            return None
        return GameplayProposal(command, conclusions, provision_context=self.context())

    def _wait(self, reason, *, retry=False):
        if self.memory.session.provisions.reason != reason:
            self.memory.session.provisions.reason = reason
            self.memory.checkpoint()
        if retry:
            self.retry_inputs = self._inputs()
            self.retry_at = self.clock() + 5.0
        return GameplayProposal()

    def choose(self):
        """Ask each provisioning decision once, in order, and send the first command it returns."""
        if not self.memory.session.provisions.needed:
            return None
        proposal = self._room_gate() or self._score_check() or self._inventory() or self._equipment()
        if proposal is not None:
            return proposal
        assessed = self._recorded_assessments()
        return self._carried(assessed) or self._identify() or self._containers(assessed) or self._fountain(assessed) or self._retry_wait() or self._known_sources(assessed)

    def _room_gate(self):
        session = self.memory.session
        if session.combat.fighting or not session.room.current or not session.room.presence_complete:
            return self._wait("Provisioning waits for a complete current room outside combat")
        return None

    def _score_check(self):
        state = self.memory.session.provisions
        if state.task.get("verify_need") and (state.hungry is True or state.thirsty is True):
            return self._proposal("score")
        return None

    def _inventory(self):
        status = self.memory.session.provisions.inventory_status
        if status == "unknown":
            return self._proposal("inventory") or self._wait("Inventory is unavailable or its check already failed")
        if status != "complete":
            return self._wait("A complete visible inventory is required")
        return None

    def _equipment(self):
        """Worn rows are reported before use. A missing equipment command does not block carried food."""
        state = self.memory.session.provisions
        if state.equipped_status != "unknown":
            return None
        proposal = self._proposal("equipment")
        if proposal is not None:
            return proposal
        if not self.memory.session.command_available("equipment"):
            state.equipped_status = "unavailable"
        return None

    def _recorded_assessments(self):
        """A direct server identify assessment establishes an owned selector even when short inventory descriptions cannot be matched to physical IDs."""
        state = self.memory.session.provisions
        assessed = dict(state.assessed)
        for index, entry in enumerate(state.inventory):
            selector = state.selector(index)
            if selector and selector not in assessed and entry.kind:
                assessed[selector] = {"kind": entry.kind, "nonempty": entry.nonempty, "aliases": entry.aliases, "liquid": entry.liquid}
        return assessed

    def _carried(self, assessed):
        return self._satisfy_request(assessed) or self._drink_carried(assessed) or self._eat_carried(assessed)

    def _satisfy_request(self, assessed):
        state = self.memory.session.provisions
        if not state.searching or not any(item["kind"] == "food" if state.requested_type == "food" else item["kind"] == "vessel" and item.get("nonempty") is True for item in assessed.values()):
            return None
        state.complete_request()
        self.memory.checkpoint()
        if not state.needed:
            return GameplayProposal()
        return None

    def _drink_carried(self, assessed):
        state = self.memory.session.provisions
        if state.thirsty is not True and not (state.searching and state.requested_type == "drink"):
            return None
        for selector, item in assessed.items():
            if item["kind"] != "vessel":
                continue
            proposal = self._vessel_command(selector, item, state)
            if proposal is not None:
                return proposal
        return None

    def _vessel_command(self, selector, item, state):
        if item.get("nonempty") is None:
            return self._proposal("look in " + selector)
        if state.thirsty is True and item["nonempty"]:
            return self._proposal("drink " + selector)
        return None

    def _containers(self, assessed):
        """Record one level of a confirmed container. Do not get, and do not walk nested bags."""
        for selector, item in assessed.items():
            if item.get("kind") != "container" or "contents" in item or item.get("closed") is True:
                continue
            proposal = self._proposal("look in " + selector)
            if proposal is not None:
                return proposal
        return None

    def _fountain(self, assessed):
        """Drink a remembered selector when no confirmed vessel is on hand. Never send bare drink."""
        state = self.memory.session.provisions
        if state.thirsty is not True or any(item.get("kind") == "vessel" for item in assessed.values()):
            return None
        selector = self._fountain_selector()
        if not selector:
            return None
        return self._proposal("drink " + selector)

    def _fountain_selector(self):
        state = self.memory.session.provisions
        visit = self.memory.session.room
        room = self.memory.room_by_id(visit.room_id)
        items = room.items if room is not None else []
        for row in state.fountains:
            if row.get("room_id") != visit.room_id:
                continue
            selector = row.get("selector") or ""
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", selector) is None:
                continue
            item_id = row.get("item_id") or ""
            present = bool(item_id) and any(item.item_id == item_id for item in items)
            keyword = any(item.matches_keyword(selector) is True for item in items)
            if present or keyword or not item_id:
                return selector
        return ""

    def _eat_carried(self, assessed):
        if self.memory.session.provisions.hungry is not True:
            return None
        for selector, item in assessed.items():
            if item["kind"] != "food":
                continue
            proposal = self._proposal("eat " + selector)
            if proposal is not None:
                return proposal
        return None

    def _identify(self):
        """Bounded identify probes are non-destructive type checks, never guessed consumption. The server may refuse an unavailable spell; do not retry it."""
        session = self.memory.session
        if not session.command_available("cast"):
            return None
        state = session.provisions
        for entry in state.inventory[:16]:
            words = re.findall(r"[A-Za-z][A-Za-z0-9'-]*", entry.name)
            if not words:
                continue
            selector = words[-1].lower()
            if selector in state.assessed:
                continue
            proposal = self._proposal("cast 'identify' " + selector)
            if proposal is not None:
                return proposal
        return None

    def _retry_wait(self):
        if self.clock() < self.retry_at and self.retry_inputs == self._inputs():
            return GameplayProposal()
        return None

    def _known_sources(self, assessed):
        result = self.knowledge.provision_supply()
        if not self._supply_usable(result):
            return self._wait("Provision knowledge is unavailable, stale, or awaiting evidence", retry=True)
        return self._first_source(result, assessed) or self._list_current_shop() or self._no_source()

    def _first_source(self, result, assessed):
        for option in self._ordered_sources(result, assessed):
            proposal = self._source_action(option, result)
            if proposal is not None:
                return proposal
        return None

    def _supply_usable(self, result):
        return result.status in {"value", "incomplete", "empty"} and result.value is not None and self.knowledge.is_current(result)

    def _ordered_sources(self, result, assessed):
        """Preserve caller order, preferring a source at the current location."""
        sources = {source.source_id: source for source in result.value.sources}
        candidates = result.value.drink if self._desired_type() == "drink" else result.value.food
        options = []
        for identifier in candidates:
            options.extend(self._options_for(sources[identifier], sources, result, assessed))
        options.sort(key=lambda option: self.learned.room_id(option[0], result) != self.memory.session.room.room_id)
        return options

    def _desired_type(self):
        state = self.memory.session.provisions
        if state.searching:
            return state.requested_type
        if state.thirsty is True:
            return "drink"
        return "food"

    def _options_for(self, source, sources, result, assessed):
        if source.kind == "drink" and source.means == "fill":
            return self._fill_options(source, sources, result, assessed)
        shop = sources.get(source.shop_id)
        if shop is None:
            return []
        return [(shop.room_id, source, source.name, False, shop)]

    def _fill_options(self, source, sources, result, assessed):
        vessel = next((selector for selector, item in assessed.items() if item["kind"] == "vessel" and source.vessel in item.get("aliases", ())), "")
        if vessel:
            return [(source.room_id, source, vessel, True, None)]
        options = []
        for shop_id in result.value.open_shops:
            shop = sources[shop_id]
            if source.vessel in (shop.vessels or ()):
                options.append((shop.room_id, source, source.vessel, False, shop))
        return options

    def _source_action(self, option, result):
        room_frame, _, selector, fill, shop = option
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", selector) is None:
            return None
        destination = self.learned.room_id(room_frame, result)
        if not destination:
            return None
        if destination != self.memory.session.room.room_id:
            return self._travel(destination, result)
        if fill:
            return self._fill(selector, result)
        return self._shop_purchase(shop, selector, destination, result)

    def _travel(self, destination, result):
        routed = self.learned.route_to(destination, (result,))
        if routed.command:
            return replace(routed, provision_context=self.context())
        return None

    def _fill(self, selector, result):
        """This contract names a room, not a fountain keyword. At a fresh known destination, attempt the server's default fountain once; refusal cannot establish contents and blocks unchanged retries."""
        return self._proposal("fill " + selector, (result,))

    def _shop_purchase(self, shop, selector, destination, result):
        holder = self._matching_keeper(shop, result)
        if holder is None:
            return None
        if not self._listed_shop(destination, holder):
            return self._list_shop(result)
        if self._spendable_coins() is None:
            return self._score_coins(result)
        if not self._priced_offer(selector):
            return None
        return self._buy(selector, result)

    def _list_shop(self, result):
        return self._proposal("list", (result,))

    def _score_coins(self, result):
        return self._proposal("score", (result,))

    def _buy(self, selector, result):
        return self._proposal("buy " + selector, (result,))

    def _matching_keeper(self, shop, result):
        holder = keeper(self.memory)
        if holder is None:
            return None
        if not shop.keeper_id:
            return holder
        names = WorldFrameNames.from_memory(result.request.player_name, self.memory)
        if shop.keeper_id != names.npc(holder.being_id, holder.name):
            return None
        return holder

    def _listed_shop(self, destination, holder):
        state = self.memory.session.provisions
        visit = self.memory.session.room
        return state.shop_room_id == destination and state.shop_visit_id == visit.visit_id and state.shop_keeper_id == holder.being_id

    def _spendable_coins(self):
        session = self.memory.session
        wealth = session.wealth
        if wealth.coin_source_id or wealth.coins_current:
            return wealth.spendable_silver
        return session.provisions.coins

    def _priced_offer(self, selector):
        session = self.memory.session
        offers = [offer for offer in session.provisions.offers if selector.casefold() in offer["name"].casefold().split()]
        coins = self._spendable_coins()
        return len(session.provisions.offers) == 1 and len(offers) == 1 and coins - offers[0]["price"] >= session.intent.reserve and offers[0]["level"] <= session.progress.level

    def _list_current_shop(self):
        state = self.memory.session.provisions
        if keeper(self.memory) is None or state.shop_visit_id == self.memory.session.room.visit_id:
            return None
        return self._proposal("list")

    def _no_source(self):
        state = self.memory.session.provisions
        nested = nested_report(state.assessed)
        if nested:
            return self._wait(nested, retry=True)
        worn = [entry.name for entry in state.equipped if not entry.kind]
        if worn:
            return self._wait("Equipped items are visible and unclassified: " + "; ".join(worn), retry=True)
        return self._wait("No confirmed accessible carried provision or usable known source; item types, routes, stock, funds, or vessel-seller evidence may be missing", retry=True)
