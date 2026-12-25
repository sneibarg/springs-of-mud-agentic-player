"""Deterministic provision expressions; unrelated retained sources survive refreshes."""
from som_agentic_player.km.KmSyntax import km_string, now_has, player_frame, provision_frame, seq
from dataclasses import replace
from som_agentic_player.memory.ProvisionSource import ProvisionSource


def merged_sequence(subject, slot, managed, current):
    index = f"(the {slot} of {subject})"
    # Remove this projection's managed identities, then append its current ordered
    # membership. Repeating after an unknown HTTP outcome cannot duplicate rows.
    retained = f"(forall-seq ?old in {index} where ((the seq-length of (forall-seq ?managed in {seq(managed)} where (?managed = ?old) ?managed)) = 0) ?old)"
    value = f"(if (has-value {index}) then ({retained} append {seq(current)}) else {seq(current)})"
    return value


def merge_index(player, slot, managed, current):
    value = merged_sequence(player_frame(player), slot, managed, current)
    # Slot expressions are lazy in KM. Bind the old sequence before now-has;
    # storing a self-reference would read the replaced slot and lose its history.
    replacement = now_has(player_frame(player), [(slot, "?stock")])
    return f"(forall-seq ?stock in (:seq {value}) {replacement})"


def source_forms(player, payload, state, names):
    if not isinstance(payload.get("sources"), list):
        raise ValueError("Provision source evidence requires an ordered source list")
    sources = [ProvisionSource.from_json(row) for row in payload["sources"]]
    if any(source.kind == "drink" and source.means not in {"", "buy", "fill"} for source in sources):
        raise ValueError("Unknown drink source means")
    if len({source.source_id for source in sources}) != len(sources):
        raise ValueError("Duplicate provision source identities")
    current = state["provisions"].copy()
    managed = state["provision_managed"].copy()
    replace_shop = payload.get("replace_shop_id")
    if replace_shop is not None:
        if not isinstance(replace_shop, str) or replace_shop not in current or current[replace_shop].kind != "shop":
            raise ValueError("A shop refresh requires its known identity")
        current = {identifier: source for identifier, source in current.items() if source.shop_id != replace_shop}
    forms = []
    for source in sources:
        prior = current.get(source.source_id)
        old = managed.get(source.source_id)
        if old is not None and old != source.kind:
            raise ValueError("A provision identity cannot change kind")
        if source.room_id and source.room_id not in state["rooms"]:
            raise ValueError("A provision location requires an observed explored room")
        if source.keeper_id and source.keeper_id not in state["npcs"]:
            raise ValueError("A provision keeper requires an indexed observed NPC")
        subject = provision_frame(player, source.kind, source.source_id)
        shop = provision_frame(player, "shop", source.shop_id) if source.shop_id else "nil"
        room = names.room(source.room_id) if source.room_id else "nil"
        if source.kind == "shop":
            pairs = [("instance-of", "Som-Provision-Shop"), ("som-shop-name", km_string(source.name)), ("som-shop-room", room)]
            if source.keeper_id:
                pairs.append(("som-shop-keeper", state["npcs"].get(source.keeper_id, "nil")))
            if source.vessels is not None:
                pairs.append(("som-shop-vessel", seq(km_string(value) for value in source.vessels)))
        elif source.kind == "food":
            pairs = [("instance-of", "Som-Food-Source"), ("som-food-name", km_string(source.name)), ("som-supply-shop", shop)]
        else:
            pairs = [("instance-of", "Som-Drink-Source"), ("som-drink-name", km_string(source.name)), ("som-drink-means", source.means or "nil"), ("som-supply-shop", shop), ("som-fountain-room", room), ("som-drink-vessel", km_string(source.vessel) if source.vessel else "nil")]
        forms.append(now_has(subject, pairs))
        current[source.source_id] = replace(source, vessels=prior.vessels, keeper_id=source.keeper_id or prior.keeper_id) if source.kind == "shop" and source.vessels is None and prior is not None else source
        managed[source.source_id] = source.kind
    for kind, slot in (("shop", "som-known-shop"), ("food", "som-known-food"), ("drink", "som-known-drink")):
        forms.append(merge_index(player, slot, [provision_frame(player, kind, identifier) for identifier, source_kind in managed.items() if source_kind == kind], [provision_frame(player, kind, source.source_id) for source in current.values() if source.kind == kind]))
    state["provisions"] = current
    state["provision_managed"] = managed
    return forms
