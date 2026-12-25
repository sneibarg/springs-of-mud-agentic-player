"""Actual balances, conservative owned-asset classification, and buyer quotes."""
import re

from som_agentic_player.memory.WealthItem import WealthItem
from som_agentic_player.observe.MemoryObservation import parse_score
from som_agentic_player.observe.ProvisionReading import inventory, keeper
from som_agentic_player.text.OutputPatterns import match_output

_CHANGES = {"buy", "sell", "get", "give", "drop", "put", "eat", "drink", "fill", "pour", "wear", "wield", "hold", "remove", "sacrifice", "donate", "junk", "split", "heal", "train", "practice", "repair", "bribe", "recite", "quaff", "brandish", "zap"}
_MOVEMENT = {"north", "south", "east", "west", "up", "down", "recall", "flee"}


def receive(memory, lines, command, raw, events):
    session = memory.session
    wealth = session.wealth
    verb, _, argument = command.partition(" ")
    identify = verb == "cast" and re.fullmatch(r"(?:'identify'|identify)\s+[A-Za-z][A-Za-z0-9'-]*", argument)
    unsafe = any(event["kind"] in {"exchange", "combat", "arrival", "departure"} for event in events)
    if verb in _CHANGES or verb == "cast" and not identify or any(event["kind"] == "exchange" or event["kind"] == "outcome" and "DEAD" in event["text"] for event in events):
        wealth.invalidate()
        session.provisions.coins = None
        session.intent.gear_invalidated_at = len(session.evidence.records)
    if verb in _MOVEMENT or command == "look" or any(event["kind"] in {"arrival", "departure"} for event in events):
        wealth.invalidate_quotes()
    safe = [event["text"] for event in events if event["kind"] not in {"utterance", "social", "environment", "exchange", "combat", "arrival", "departure"}]
    if command in {"score", "worth"}:
        pattern = "provision_money" if command == "score" else "wealth_worth"
        money = [match for line in safe if (match := match_output(pattern, line.strip())) is not None]
        complete = command == "worth" or parse_score(safe) is not None and any(match_output("score_vitals", line.strip()) is not None for line in safe)
        if complete and not unsafe and len(money) == 1:
            wealth.observe_coins(int(money[0]["gold"]), int(money[0]["silver"]), raw.observation_id)
            session.provisions.coins = wealth.spendable_silver
        else:
            wealth.invalidate(coins=True, assets=False)
            session.provisions.coins = None
        session.intent.gear_invalidated_at = len(session.evidence.records)
        return command == "worth"
    if command == "inventory":
        rows = inventory(safe) if not unsafe and not any(event["kind"] == "utterance" for event in events) else None
        if rows is None:
            wealth.invalidate(coins=False)
        else:
            wealth.observe_assets([WealthItem(f"{raw.observation_id}:inventory:{index}", row.name, quantity=row.count, equipped=False, source_id=raw.observation_id) for index, row in enumerate(rows)], raw.observation_id)
    if identify and wealth.assets_current and wealth.inventory_complete and len(wealth.items) == 1 and wealth.items[0].quantity == 1 and not unsafe:
        summaries = [match for line in safe if (match := match_output("provision_identify", line.strip())) is not None]
        if len(summaries) == 1:
            summary = summaries[0]
            selector = argument.split()[-1]
            aliases = tuple(summary["name"].split())
            if aliases and all(re.fullmatch(r"[A-Za-z][A-Za-z0-9'-]*", alias) for alias in aliases) and any(alias.casefold().startswith(selector.casefold()) for alias in aliases):
                item = wealth.items[0]
                item.aliases = aliases
                item.kind = "gem" if summary["kind"] == "gem" else "gear" if summary["kind"] in {"weapon", "armor", "light", "clothing", "shield"} else "other"
                item.gemstone_type = " ".join(aliases).casefold() if item.kind == "gem" else ""
                item.source_id = raw.observation_id
                item.retained, item.surplus = None, None
                wealth.revision += 1
    if verb == "value":
        item = wealth.resolve(argument.strip())
        holder = keeper(memory)
        quotes = [match for line in safe if (match := match_output("wealth_quote", line.strip())) is not None]
        if item is not None:
            item.sellable, item.quoted_silver, item.buyer_id, item.quote_source_id = None, None, "", ""
            if holder is not None and not unsafe and len(quotes) == 1 and quotes[0]["name"] == item.name:
                item.quoted_silver = int(quotes[0]["gold"]) * 100 + int(quotes[0]["silver"])
                item.sellable = item.quoted_silver > 0
                item.buyer_id, item.quote_source_id = holder.being_id, raw.observation_id
            wealth.revision += 1
        return True
    return False
