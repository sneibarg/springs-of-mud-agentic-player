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
    if verb in _MUTATIONS or verb in {"cast", "recite", "quaff", "brandish", "zap"} and not re.fullmatch(r"(?:'identify'|identify)\s+[A-Za-z][A-Za-z0-9'-]*", argument) or any(event["kind"] == "exchange" or event["kind"] == "outcome" and "DEAD" in event["text"] for event in events):
        state.invalidate()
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
        state.inventory_status = "unreadable" if rows is None else "complete"
        state.inventory_source = raw.observation_id
        state.assessed.clear()
        if rows is not None:
            state.inventory = rows
        state.reason = "Inventory output is incomplete or unreadable" if rows is None else ""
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
            kind = {"food": "food", "drink_con": "vessel", "drink_container": "vessel"}.get(match["kind"].lower(), "other")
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
            purchase = state.task.get("purchase", {})
            if assessment["nonempty"] and assessment.get("liquid") and len(state.inventory) == 1 and state.inventory[0].count == 1 and state.inventory[0].name == purchase.get("name") and purchase.get("visit_id") == session.room.visit_id:
                refs = (purchase["source_id"], assessment["identity_source_id"], raw.observation_id)
                return [ProvisionSource(purchase["shop_id"] + ":drink:" + target, "drink", target, shop_id=purchase["shop_id"], means="buy", source_ids=refs)], True
        return [], True
    if verb in {"eat", "drink", "fill", "buy", "pour"}:
        if verb in {"eat", "drink"}:
            success = any(line.strip().startswith("You " + verb + " ") for line in safe_lines)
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
