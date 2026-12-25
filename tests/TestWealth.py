import json
import unittest
from types import SimpleNamespace

from tests.TestProvisions import PROMPT, merchant, setup
from tests.test_evidence_handoff import _bound
from tests.test_gameplay_engine import _SCORE
from som_agentic_player.knowledge.InferenceCoordinator import InferenceCoordinator
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.WealthItem import WealthItem
from som_agentic_player.memory.WealthState import WealthState
from som_agentic_player.session.RuntimeCheckpoint import RuntimeCheckpoint
from som_agentic_player.memory.ProvisionSource import ProvisionSource
from som_agentic_player.knowledge.ProvisionSupply import ProvisionSupply
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.runtime.RuntimeSession import RuntimeSession


class TestWealth(unittest.TestCase):
    def test_score_tracks_actual_denominations_and_zero_separately_from_unknown(self):
        memory, knowledge, pipeline, client, engine = setup()
        self.assertIsNone(memory.session.wealth.spendable_silver)
        pipeline.receive([*_SCORE[:-1], "You have scored 200 exp, and have 3 gold and 27 silver coins."], "score", origin="gameplay", prompt=PROMPT)
        wealth = memory.session.wealth
        self.assertEqual((wealth.gold, wealth.silver, wealth.spendable_silver), (3, 27, 327))
        self.assertEqual(memory.session.provisions.coins, 327)
        pipeline.receive(["You have 0 gold, 0 silver, and 200 experience (800 exp to level)."], "worth", origin="gameplay", prompt=PROMPT)
        self.assertTrue(wealth.coins_current)
        self.assertEqual(wealth.spendable_silver, 0)

    def test_partial_spoken_and_help_balances_are_not_actual_cash(self):
        memory, knowledge, pipeline, client, engine = setup()
        text = "You have 9 gold, 2 silver, and 100 experience (900 exp to level)."
        pipeline.receive([text], "help worth", origin="bootstrap", prompt=PROMPT)
        pipeline.receive(["Baker says '" + text + "'"], "", origin="gameplay", prompt=PROMPT)
        pipeline.feed([text], "worth", origin="gameplay", complete=False)
        self.assertIsNone(memory.session.wealth.spendable_silver)
        pipeline.feed([], "worth", origin="gameplay", prompt=PROMPT)
        self.assertEqual(memory.session.wealth.spendable_silver, 902)

    def test_malformed_score_invalidates_balance_without_inventing_zero(self):
        memory, knowledge, pipeline, client, engine = setup()
        memory.session.wealth.observe_coins(2, 5, "previous")
        pipeline.receive(["You have scored 2 exp, and have 8 gold and 1 silver coins."], "score", origin="gameplay", prompt=PROMPT)
        self.assertIsNone(memory.session.wealth.spendable_silver)
        self.assertEqual(memory.session.wealth.gold, 2)
        self.assertIsNone(memory.session.provisions.coins)

    def test_typed_gemstones_keep_counts_and_saleability_separate(self):
        wealth = WealthState()
        wealth.observe_coins(4, 8, "cash")
        wealth.observe_assets([WealthItem("ruby", "rubies", quantity=3, kind="gem", gemstone_type="ruby", equipped=False, sellable=True), WealthItem("emerald", "emeralds", quantity=2, kind="gem", gemstone_type="emerald", equipped=False), WealthItem("ruby-2", "another ruby", kind="gem", gemstone_type="ruby", equipped=False, sellable=False)], "inventory")
        self.assertEqual(wealth.gemstones, {"ruby": 4, "emerald": 2})
        self.assertEqual(wealth.sellable_gemstones, {"ruby": 3})
        self.assertEqual([item.item_id for item in wealth.sale_candidates], ["ruby"])
        self.assertEqual(wealth.spendable_silver, 408)

    def test_unworn_gear_is_not_automatically_surplus(self):
        wealth = WealthState()
        wealth.observe_assets([WealthItem("sword", "a sword", kind="gear", equipped=False, sellable=True)], "inventory")
        self.assertEqual(wealth.surplus_gear, ())
        self.assertEqual(wealth.sale_candidates, ())
        wealth.assess_surplus([], "explicit keep policy")
        self.assertEqual([item.item_id for item in wealth.sale_candidates], ["sword"])

    def test_equipped_reserved_and_unknown_equipment_states_are_protected(self):
        wealth = WealthState()
        wealth.observe_assets([WealthItem("worn", "armor", kind="gear", equipped=True, sellable=True), WealthItem("reserve", "backup sword", kind="gear", equipped=False, sellable=True), WealthItem("extra", "extra sword", quantity=2, kind="gear", equipped=False, sellable=True), WealthItem("unknown", "shield", kind="gear", sellable=True)], "inventory")
        wealth.assess_surplus(["reserve"], "keep policy")
        self.assertEqual([(item.item_id, item.quantity) for item in wealth.surplus_gear], [("extra", 2)])
        self.assertEqual([item.item_id for item in wealth.sale_candidates], ["extra"])
        self.assertIsNone(wealth.items[-1].surplus)

    def test_bound_asset_census_protects_current_wanted_gear(self):
        memory, knowledge, pipeline, client, engine = setup()
        memory.session.intent.wanted_item_ids = ["wanted"]
        raw = memory.session.evidence.append("server_response", origin="gameplay", payload={"complete": True})
        pipeline.wealth_assets([WealthItem("wanted", "wanted sword", kind="gear", equipped=False, sellable=True), WealthItem("extra", "extra sword", kind="gear", equipped=False, sellable=True)], raw, keep_item_ids=[])
        self.assertEqual([item.item_id for item in memory.session.wealth.sale_candidates], ["extra"])
        self.assertFalse(memory.session.evidence.records[-1].transferable)
        pipeline.wealth_assets([WealthItem("wanted", "wanted sword", kind="gear", equipped=False, retained=False, surplus=True, sellable=True)], raw)
        self.assertEqual(memory.session.wealth.sale_candidates, ())

    def test_census_rejects_model_partial_and_foreign_sources_atomically(self):
        memory, knowledge, pipeline, client, engine = setup()
        wealth = memory.session.wealth
        for source, complete in (("model", True), ("server", False)):
            raw = memory.session.evidence.append("server_response", origin="gameplay", source=source, payload={"complete": complete})
            with self.assertRaises(ValueError):
                pipeline.wealth_assets([WealthItem("ruby", "ruby", kind="gem", gemstone_type="ruby")], raw)
            self.assertIs(memory.session.wealth, wealth)
        raw = memory.session.evidence.append("server_response", origin="gameplay", payload={"complete": True})
        with self.assertRaises(ValueError):
            pipeline.wealth_assets([WealthItem("duplicate", "ruby"), WealthItem("duplicate", "emerald")], raw)
        self.assertIs(memory.session.wealth, wealth)

    def test_inventory_groups_remain_unclassified_until_identity_is_established(self):
        memory, knowledge, pipeline, client, engine = setup()
        pipeline.receive(["You are carrying:", "( 3) a ruby"], "inventory", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["Object 'ruby gem' is type gem, extra flags none."], "cast 'identify' ruby", origin="gameplay", prompt=PROMPT)
        wealth = memory.session.wealth
        self.assertEqual(wealth.items[0].quantity, 3)
        self.assertEqual(wealth.items[0].kind, "unknown")
        self.assertFalse(wealth.to_review()["classification_complete"])
        self.assertEqual(wealth.gemstones, {})

    def test_identify_single_root_records_gem_type_and_not_intrinsic_sale_price(self):
        memory, knowledge, pipeline, client, engine = setup()
        pipeline.receive(["You are carrying:", "a ruby"], "inventory", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["Object 'ruby gem' is type gem, extra flags none.", "Weight is 1, value is 9999, level is 0."], "cast 'identify' ruby", origin="gameplay", prompt=PROMPT)
        self.assertEqual(memory.session.wealth.gemstones, {"ruby gem": 1})
        self.assertEqual(memory.session.wealth.sellable_gemstones, {})
        self.assertIsNone(memory.session.wealth.items[0].quoted_silver)

    def test_buyer_quote_updates_potential_sale_only_and_expires_on_movement(self):
        memory, knowledge, pipeline, client, engine = setup()
        merchant(memory)
        pipeline.receive(["You are carrying:", "a ruby"], "inventory", origin="gameplay", prompt=PROMPT)
        pipeline.receive(["Object 'ruby gem' is type gem, extra flags none."], "cast 'identify' ruby", origin="gameplay", prompt=PROMPT)
        memory.session.wealth.observe_coins(1, 7, "cash")
        pipeline.receive(["I'll give you 12 silver and 2 gold coins for a ruby."], "value ruby", origin="gameplay", prompt=PROMPT)
        wealth = memory.session.wealth
        self.assertEqual(wealth.items[0].quoted_silver, 212)
        self.assertEqual(wealth.sellable_gemstones, {"ruby gem": 1})
        self.assertEqual(wealth.spendable_silver, 107)
        pipeline.receive(["Alley", "[Exits: south]"], "north", origin="gameplay", prompt=PROMPT)
        self.assertIsNone(wealth.items[0].quoted_silver)
        self.assertEqual(wealth.sellable_gemstones, {})
        self.assertEqual(wealth.gemstones, {"ruby gem": 1})

    def test_mutations_invalidate_cash_and_assets_without_guessing_receipt_deltas(self):
        for command, output in (("buy bread", "You buy bread for 5 silver."), ("sell ruby", "You sell a ruby for 2 silver and 3 gold pieces."), ("give 1 gold baker", "OK."), ("heal light", "You feel better.")):
            with self.subTest(command=command):
                memory, knowledge, pipeline, client, engine = setup()
                wealth = memory.session.wealth
                wealth.observe_coins(4, 20, "cash")
                wealth.observe_assets([WealthItem("ruby", "ruby", kind="gem", gemstone_type="ruby", equipped=False, sellable=True)], "inventory")
                pipeline.receive([output], command, origin="gameplay", prompt=PROMPT)
                self.assertIsNone(wealth.spendable_silver)
                self.assertIsNone(wealth.gemstones)
                self.assertEqual(wealth.sale_candidates, ())
                self.assertIsNone(memory.session.provisions.coins)

    def test_checkpoint_roundtrip_preserves_inventory_identity_and_raw_denominations(self):
        wealth = WealthState()
        wealth.observe_coins(2, 123, "cash")
        wealth.observe_assets([WealthItem("Ruby-ID", "ruby", kind="gem", gemstone_type="ruby", equipped=False, sellable=True)], "inventory")
        session = PlaySession(wealth=wealth)
        restored = PlaySession.from_json(json.loads(json.dumps(session.to_review())))
        self.assertEqual(restored.wealth, wealth)
        self.assertEqual((restored.wealth.gold, restored.wealth.silver), (2, 123))
        self.assertIsNone(PlaySession.from_json({}).wealth.spendable_silver)

    def test_restart_archives_assets_without_granting_new_login_spending_power(self):
        memory, account, agent, player, binding = _bound()
        memory.session.wealth.observe_coins(50, 10, "cash")
        restored, _ = RuntimeCheckpoint.capture(agent, memory).restore()
        self.assertIsNone(restored.session.wealth.spendable_silver)
        self.assertEqual(restored.prior_sessions[-1].wealth.gold, 50)

    def test_invalid_counts_and_inconsistent_surplus_are_rejected(self):
        for data in ({"gold": -1}, {"gold": True}, {"coins_current": True}, {"assets_current": "true"}):
            with self.assertRaises(ValueError):
                WealthState.from_json(data)
        for arguments in ({"quantity": 0}, {"kind": "gem"}, {"kind": "gear", "equipped": True, "retained": False, "surplus": True}):
            with self.assertRaises(ValueError):
                WealthItem("id", "item", **arguments)

    def test_wealth_changes_invalidate_inference_and_local_spending_proposals(self):
        memory, knowledge, pipeline, client, engine = setup()
        coordinator = InferenceCoordinator(memory, knowledge, inputs=lambda: {})
        before = coordinator._hashes()
        memory.session.wealth.observe_coins(1, 5, "cash")
        self.assertNotEqual(before, coordinator._hashes())
        memory.session.provisions.request("food")
        original = engine.provisions.choose
        def changed():
            proposal = original()
            memory.session.wealth.observe_coins(0, 0, "later cash")
            return proposal
        engine.provisions.choose = changed
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])

    def test_spending_uses_current_cash_and_cannot_fall_back_to_stale_mirror(self):
        memory, knowledge, pipeline, client, engine = setup()
        merchant(memory)
        state = memory.session.provisions
        state.request("food")
        state.inventory_status = "complete"
        names = WorldFrameNames.from_memory("Player-A", memory)
        supply = ProvisionSupply((ProvisionSource("*Shop", "shop", "Bakery", room_id=names.room(memory.session.room.room_id)), ProvisionSource("*Food", "food", "bread", shop_id="*Shop")), ("*Shop",), ("*Food",), (), (), (True, True, True))
        result = SimpleNamespace(status="value", value=supply, request=SimpleNamespace(player_name="Player-A"))
        knowledge.provision_supply = lambda: result
        knowledge.is_current = lambda value: value is result
        pipeline.receive(["[Lv Price Qty] Item", "[ 0    12 -- ] bread"], "list", origin="gameplay", prompt=PROMPT)
        state.coins = 9999
        memory.session.wealth.observe_coins(0, 5, "actual cash")
        self.assertEqual(engine.provisions.choose().command, "")
        memory.session.wealth.invalidate(coins=True, assets=False)
        self.assertEqual(engine.provisions.choose().command, "score")

    def test_manual_handoff_and_changed_connection_invalidate_live_wealth(self):
        for manual in (False, True):
            with self.subTest(manual=manual):
                memory, knowledge, pipeline, client, engine = setup()
                session = RuntimeSession("Agent", None, lambda *args: None)
                session.memory = memory
                session.control = SimpleNamespace(handle=lambda command: "")
                session.maintain = lambda reason: None
                session.account = SimpleNamespace(auth=object(), session=SimpleNamespace(token="lease"))
                memory.session.wealth.observe_coins(5, 0, "cash")
                memory.session.wealth.observe_assets([], "inventory")
                if manual:
                    session.host_session = SimpleNamespace(status=lambda: SimpleNamespace(owner="runtime"), _release=lambda token: None)
                    self.assertEqual(session.manual(), "Manual.")
                else:
                    session._change_session(lambda: setattr(session.account, "session", object()))
                self.assertIsNone(memory.session.wealth.spendable_silver)
                self.assertFalse(memory.session.wealth.assets_current)
                self.assertEqual(memory.session.wealth.gold, 5)
