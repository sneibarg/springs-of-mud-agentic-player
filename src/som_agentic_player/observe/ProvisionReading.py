"""Server-text provision readers. Display names never supply item types or aliases."""
import re

from som_agentic_player.memory.ProvisionSource import ProvisionSource
from som_agentic_player.memory.ProvisionState import ProvisionEntry
from som_agentic_player.observe.MemoryObservation import parse_score
from som_agentic_player.text.OutputPatterns import match_output

_MUTATIONS = {"buy", "get", "drop", "give", "sell", "put", "eat", "drink", "fill", "pour", "wear", "wield", "hold", "remove", "sacrifice", "donate", "recall", "flee"}
_PROTECTED = {"help", "commands", "who", "areas", "login"}


def observe_needs(state, lines, source):
    for line in lines:
        match = match_output("provision_need", line.strip())
        if match is not None:
            state.need(match["need"], True, source)
        elif line.strip() == "You are no longer hungry.":
            state.need("hungry", False, source)
        elif line.strip() == "Your thirst is quenched.":
            state.need("thirsty", False, source)


def inventory(lines):
    text = [line.strip() for line in lines if line.strip() and match_output("provision_need", line.strip()) is None]
    if not text or text[0] != "You are carrying:":
        return None
    if text[1:] == ["Nothing."]:
        return []
    if len(text) < 2:
        return None
    rows = []
    for line in text[1:]:
        match = match_output("provision_inventory_row", line)
        if match is None or line == "Nothing." or match["name"].endswith((".", "!", "?")):
            return None
        rows.append(ProvisionEntry(match["name"], int(match["count"] or 1)))
    return rows


def equipment(lines):
    text = [line.strip() for line in lines if line.strip() and match_output("provision_need", line.strip()) is None]
    if not text or text[0] != "You are using:":
        return None
    if text[1:] == ["Nothing."]:
        return []
    if len(text) < 2:
        return None
    rows = []
    for line in text[1:]:
        match = match_output("provision_equipment_row", line)
        if match is None:
            return None
        rows.append(ProvisionEntry(match["name"].strip(), slot=match["slot"].strip(), worn=True))
    return rows


def container_holds(lines):
    """One level of a carried container. Drink vessels use the volume sentence instead."""
    text = [line.strip() for line in lines if line.strip() and match_output("provision_need", line.strip()) is None]
    if len(text) == 1 and text[0] in {"It is closed.", "That is not a container.", "You do not see that here.", "Look in what?"}:
        return text[0]
    if not text or match_output("provision_container", text[0]) is None:
        return None
    if text[1:] == ["Nothing."]:
        return []
    rows = []
    for line in text[1:]:
        match = match_output("provision_inventory_row", line)
        if match is None or line == "Nothing." or match["name"].endswith((".", "!", "?")):
            return None
        rows.append({"name": match["name"], "count": int(match["count"] or 1)})
    return rows


def nested_report(assessed):
    selectors = [selector for selector, item in assessed.items() if item.get("kind") == "container" and item.get("contents")]
    if not selectors:
        return ""
    return "Supplies remain inside " + ", ".join(selectors) + "; retrieval is not attempted"


def _alias_matches(name, aliases):
    words = [word.casefold() for word in re.findall(r"[A-Za-z][A-Za-z0-9'-]*", name)]
    folded = [alias.casefold() for alias in aliases if isinstance(alias, str)]
    return any(word == alias or (len(alias) >= 3 and word.startswith(alias)) for word in words for alias in folded)


def _keep_unmatched(assessed, rows):
    kept = {}
    for selector, item in assessed.items():
        if item.get("kind") not in {"vessel", "container"}:
            continue
        if rows is not None and any(_alias_matches(row.name, item.get("aliases") or []) for row in rows):
            continue
        kept[selector] = item
    return kept


def _apply_worn(state):
    for entry in state.equipped:
        matches = [selector for selector, item in state.assessed.items() if item.get("kind") in {"vessel", "container"} and _alias_matches(entry.name, item.get("aliases") or [])]
        if len(matches) != 1:
            continue
        item = state.assessed[matches[0]]
        entry.kind = item["kind"]
        entry.aliases = list(item.get("aliases") or [])
        entry.nonempty = item.get("nonempty")
        entry.liquid = item.get("liquid") or ""


def _remember_fountain(memory, selector, source_id):
    """Bind an explicit drink argument to this room. A look sentence is not a keyword."""
    visit = memory.session.room
    if not visit.current or not visit.room_id:
        return
    room = memory.room_by_id(visit.room_id)
    items = [item for item in room.items if item.source == "object"] if room is not None else []
    matched = [item for item in items if item.matches_keyword(selector) is True]
    item_id = matched[0].item_id if len(matched) == 1 else ""
    memory.session.provisions.remember_fountain(visit.room_id, selector, item_id, source_id)


def shop_offers(lines):
    text = [line.strip() for line in lines if line.strip() and match_output("provision_need", line.strip()) is None]
    if text == ["You can't buy anything here."]:
        return []
    if not text or text[0] != "[Lv Price Qty] Item" or len(text) < 2:
        return None
    result = []
    for line in text[1:]:
        match = match_output("provision_shop_row", line)
        if match is None:
            return None
        result.append({"name": match["name"], "price": int(match["price"]), "quantity": None if match["quantity"] == "--" else int(match["quantity"]), "level": int(match["level"])})
    return result


def keeper(memory):
    visit = memory.session.room
    beings = [being for being in memory.current_beings() if being.kind in {"mobile", "npc"}]
    return beings[0] if visit.current and visit.presence_complete and len(beings) == 1 and beings[0].consider_mark == "shopkeeper" and beings[0].npc_type in {"", None, "shopkeeper"} else None


def receive(memory, lines, command, raw, events):
    """Fold complete, attributed output; return source records and local-page status."""
    session = memory.session
    state = session.provisions
    verb, _, argument = command.partition(" ")
    if verb in _PROTECTED:
        return [], False
    safe_lines = [event["text"] for event in events if event["kind"] not in {"utterance", "social", "environment", "arrival", "departure", "combat", "exchange"}]
    previous = state.assessed.get(argument.split()[0], {}).copy() if argument.split() else {}
    previous_inventory = state.inventory_status
    active = state.task.pop("active_command", "") == command
    observe_needs(state, safe_lines, raw.observation_id)
    retained_drink = previous if verb == "drink" and previous.get("kind") == "vessel" else None
    if verb in {"wear", "wield", "hold", "remove"}:
        state.invalidate(retain_worn=True)
        state.task.pop("purchase", None)
    elif verb in _MUTATIONS or verb in {"cast", "recite", "quaff", "brandish", "zap"} and not re.fullmatch(r"(?:'identify'|identify)\s+[A-Za-z][A-Za-z0-9'-]*", argument) or any(event["kind"] == "exchange" or event["kind"] == "outcome" and "DEAD" in event["text"] for event in events):
        state.invalidate()
        if retained_drink is not None:
            retained_drink = dict(retained_drink)
            retained_drink["nonempty"] = None
            state.assessed[argument.split()[0]] = retained_drink
        state.task.pop("purchase", None)
    if command == "score" and parse_score(safe_lines) is not None and any(match_output("score_vitals", line.strip()) is not None for line in safe_lines):
        state.task.pop("verify_need", None)
        for name in ("hungry", "thirsty"):
            state.need(name, f"You are {name}." in [line.strip() for line in safe_lines], raw.observation_id)
        money = [match for line in safe_lines if (match := match_output("provision_money", line.strip())) is not None]
        if len(money) == 1:
            state.coins = int(money[0]["gold"]) * 100 + int(money[0]["silver"])
        if active:
            return [], True
    if command == "score" and active:
        state.reason = "Score did not establish a complete current need/money snapshot"
        return [], True
    if command == "inventory":
        rows = inventory(safe_lines) if not any(event["kind"] in {"exchange", "arrival", "departure", "combat", "utterance"} for event in events) else None
        retained = _keep_unmatched(state.assessed, rows)
        state.inventory_status = "unreadable" if rows is None else "complete"
        state.inventory_source = raw.observation_id
        state.assessed.clear()
        state.assessed.update(retained)
        if rows is not None:
            state.inventory = rows
        state.reason = "Inventory output is incomplete or unreadable" if rows is None else ""
        return [], True
    if command == "equipment":
        rows = equipment(safe_lines) if not any(event["kind"] in {"exchange", "arrival", "departure", "combat", "utterance"} for event in events) else None
        state.equipped_status = "unreadable" if rows is None else "complete"
        if rows is not None:
            state.equipped = rows
            _apply_worn(state)
        state.reason = "Equipment output is incomplete or unreadable" if rows is None else ""
        return [], True
    if command == "list":
        holder = keeper(memory)
        rows = shop_offers(lines)
        if holder is None or rows is None or any(event["kind"] in {"arrival", "departure", "combat", "exchange", "utterance"} for event in events):
            state.offers = []
            state.shop_visit_id = ""
            state.reason = "Shop listing requires a complete page and a unique confirmed keeper"
            return [], True
        state.offers = rows
        state.shop_room_id = session.room.room_id
        state.shop_visit_id = session.room.visit_id
        state.shop_keeper_id = holder.being_id
        source = ProvisionSource("shop:" + session.room.room_id + ":" + holder.being_id, "shop", holder.name, room_id=session.room.room_id, keeper_id=holder.being_id, source_ids=(raw.observation_id,))
        return [source], True
    # Identify targets OBJ_INV on this server. Its summary supplies complete aliases.
    # Only the exact command selector confirmed by those aliases is retained.
    identified = [match for line in safe_lines if (match := match_output("provision_identify", line.strip())) is not None]
    selector = argument.split()[-1] if argument.split() else ""
    if verb == "cast" and re.fullmatch(r"(?:'identify'|identify)\s+[A-Za-z][A-Za-z0-9'-]*", argument) and len(identified) == 1 and state.inventory_status == "complete":
        match = identified[0]
        aliases = match["name"].split()
        if aliases and all(re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", word) for word in aliases) and any(word.casefold().startswith(selector.casefold()) for word in aliases):
            kind = {"food": "food", "drink_con": "vessel", "drink_container": "vessel", "container": "container"}.get(match["kind"].lower(), "other")
            state.assessed[selector] = {"kind": kind, "aliases": aliases, "source_id": raw.observation_id, "identity_source_id": raw.observation_id, "nonempty": None, "liquid": ""}
            liquids = [match for line in safe_lines if (match := match_output("provision_liquid", line.strip())) is not None]
            if len(liquids) == 1:
                state.assessed[selector]["liquid"] = liquids[0]["liquid"]
            purchase = state.task.get("purchase", {})
            # A single visible carried root, bought in this visit, binds the
            # identified owned object to the shop receipt without guessing IDs.
            if len(state.inventory) == 1 and state.inventory[0].count == 1 and state.inventory[0].name == purchase.get("name") and purchase.get("visit_id") == session.room.visit_id and kind in {"food", "vessel"}:
                shop_id = purchase["shop_id"]
                refs = (purchase["source_id"], raw.observation_id)
                previous_vessels = [vessel for record in session.evidence.records if record.kind == "provision_sources" for row in record.payload.get("sources", []) if row.get("source_id") == shop_id for vessel in row.get("vessels") or ()]
                shop = ProvisionSource(shop_id, "shop", purchase["keeper_name"], room_id=purchase["room_id"], keeper_id=purchase["keeper_id"], vessels=tuple(dict.fromkeys([*previous_vessels, selector])) if kind == "vessel" else None, source_ids=refs)
                sources = [shop]
                if kind == "food":
                    sources.append(ProvisionSource(shop_id + ":food:" + selector, "food", selector, shop_id=shop_id, source_ids=refs))
                return sources, True
        return [], True
    if verb == "cast" and re.fullmatch(r"(?:'identify'|identify)\s+[A-Za-z][A-Za-z0-9'-]*", argument):
        state.reason = "Identify did not establish a carried item type and selector"
        return [], True
    if command.startswith("look in "):
        target = command.removeprefix("look in ")
        assessment = state.assessed.get(target)
        values = [match_output("provision_contents", line.strip()) for line in safe_lines if line.strip()]
        if assessment is not None and assessment["kind"] == "vessel" and len(values) == 1 and values[0] is not None:
            assessment["nonempty"] = values[0]["empty"] is None
            assessment["source_id"] = raw.observation_id
            _apply_worn(state)
            purchase = state.task.get("purchase", {})
            if assessment["nonempty"] and assessment.get("liquid") and len(state.inventory) == 1 and state.inventory[0].count == 1 and state.inventory[0].name == purchase.get("name") and purchase.get("visit_id") == session.room.visit_id:
                refs = (purchase["source_id"], assessment["identity_source_id"], raw.observation_id)
                return [ProvisionSource(purchase["shop_id"] + ":drink:" + target, "drink", target, shop_id=purchase["shop_id"], means="buy", source_ids=refs)], True
        held = container_holds(safe_lines)
        if assessment is not None and assessment["kind"] == "container" and isinstance(held, list):
            assessment["contents"] = held
            assessment["source_id"] = raw.observation_id
            state.reason = nested_report(state.assessed)
            return [], True
        if assessment is not None and held == "It is closed.":
            assessment["closed"] = True
            state.reason = "A container is closed; its contents stay unreported"
            return [], True
        if assessment is not None and held == "That is not a container.":
            assessment["kind"] = "other"
            assessment.pop("contents", None)
            return [], True
        return [], True
    if verb in {"eat", "drink", "fill", "buy", "pour"}:
        if verb in {"eat", "drink"}:
            success = any(line.strip().startswith("You " + verb + " ") for line in safe_lines)
            if success and verb == "drink" and len(argument.split()) == 1 and previous.get("kind") != "vessel":
                _remember_fountain(memory, argument.split()[0], raw.observation_id)
            if success and state.needed:
                state.task["verify_need"] = True
            elif not success and command not in state.blocked:
                state.blocked.append(command)
        if verb == "buy":
            holder = keeper(memory)
            receipts = [match for line in lines if (match := match_output("provision_bought", line.strip())) is not None]
            if holder is not None and len(receipts) == 1 and not any(event["kind"] in {"arrival", "departure", "utterance", "combat"} for event in events):
                state.task["purchase"] = {"name": receipts[0]["name"], "room_id": session.room.room_id, "visit_id": session.room.visit_id, "keeper_id": holder.being_id, "keeper_name": holder.name, "shop_id": "shop:" + session.room.room_id + ":" + holder.being_id, "source_id": raw.observation_id}
            elif command not in state.blocked:
                state.blocked.append(command)
        if verb == "fill":
            fills = [match for line in safe_lines if (match := match_output("provision_filled", line.strip())) is not None]
            if len(argument.split()) == 1 and previous.get("kind") == "vessel" and previous.get("source_id") and previous_inventory == "complete" and len(fills) == 1 and session.room.current and not any(event["kind"] in {"arrival", "departure", "utterance", "combat"} for event in events):
                # A successful default fill uses the server's first fountain.
                # Keep the room, liquid and owned vessel; no object keyword is invented.
                refs = tuple(dict.fromkeys((previous.get("identity_source_id", previous["source_id"]), previous["source_id"], raw.observation_id)))
                return [ProvisionSource("fountain:" + session.room.room_id + ":" + argument, "drink", fills[0]["liquid"], room_id=session.room.room_id, means="fill", vessel=argument, source_ids=refs)], True
            if not fills and command not in state.blocked:
                state.blocked.append(command)
        state.reason = "Refresh inventory and confirm the remaining need after consumption or acquisition"
        return [], True
    return [], False
