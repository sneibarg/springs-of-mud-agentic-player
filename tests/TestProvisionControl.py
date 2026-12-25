import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from tests.TestProvisions import PROMPT, merchant, setup
from tests.test_evidence_handoff import _bound
from som_agentic_player.cli.__main__ import USAGE, main
from som_agentic_player.cli.ControlProtocol import UNKNOWN_COMMAND, accepted_command
from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.control.RuntimeOperationError import RuntimeOperationError
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.ProvisionState import ProvisionState
from som_agentic_player.memory.ProvisionSource import ProvisionSource
from som_agentic_player.knowledge.ProvisionSupply import ProvisionSupply
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.runtime.RuntimeSession import RuntimeSession
from som_agentic_player.session.RuntimeCheckpoint import RuntimeCheckpoint


class TestProvisionControl(unittest.TestCase):
    def test_shared_grammar_normalizes_only_supported_types(self):
        for text, command in (("provisions", "provisions"), ("  PROVISIONS  FOOD ", "provisions food"), ("provisions DRINK", "provisions drink"), ("Provisions OFF", "provisions off")):
            self.assertEqual(accepted_command(text), command)
        for text in ("provisions water", "provisions food drink", "provisions off now", "provisions on", "provisions food;quit"):
            self.assertIsNone(accepted_command(text))

    def test_cli_forwards_command_and_documents_usage(self):
        output = StringIO()
        with patch("som_agentic_player.cli.__main__.ControlClient") as client, redirect_stdout(output):
            client.return_value.invoke.return_value = "Provisions food: seeking."
            self.assertEqual(main(["provisions", "FOOD"]), 0)
            client.return_value.invoke.assert_called_once_with("provisions FOOD")
        self.assertIn("Provisions food: seeking.", output.getvalue())
        self.assertIn("provisions [food|drink|off]", USAGE)
        self.assertIn("provisions", PlayerControl.GREETING)

    def test_invalid_type_is_rejected_before_socket_creation(self):
        output = StringIO()
        with patch("som_agentic_player.cli.ControlClient.socket.socket", side_effect=AssertionError("socket opened")), redirect_stderr(output):
            self.assertEqual(main(["provisions", "water"]), 2)
        self.assertEqual(output.getvalue().strip(), UNKNOWN_COMMAND)

    def test_status_and_cancel_preserve_mode_and_observed_needs(self):
        memory, knowledge, pipeline, client, engine = setup()
        state = memory.session.provisions
        state.need("hungry", True, "observed")
        control = PlayerControl(memory=memory)
        before = dict(state.need_sources)
        self.assertEqual(control.handle("provisions"), "Provision search off.")
        self.assertEqual(control.handle("provisions drink"), "Provisions drink: seeking.")
        self.assertEqual(control.mode, "idle")
        self.assertIs(state.hungry, True)
        self.assertIsNone(state.thirsty)
        self.assertEqual(state.need_sources, before)
        control.handle("play")
        self.assertEqual(control.handle("provisions off"), "Provision search off.")
        self.assertEqual(control.mode, "play")
        self.assertTrue(state.needed)
        self.assertEqual(client.sent, [])

    def test_food_request_finishes_on_confirmed_inventory_without_eating(self):
        memory, knowledge, pipeline, client, engine = setup()
        control = PlayerControl(memory=memory)
        control.handle("provisions food")
        client.on_send.update({"inventory": ["You are carrying:", "a loaf of bread", PROMPT], "cast 'identify' bread": ["Object 'bread loaf' is type food, extra flags none.", PROMPT]})
        self.assertEqual([engine.step() for _ in range(3)], ["inventory", "cast 'identify' bread", ""])
        self.assertEqual(memory.session.provisions.request_status, "complete")
        self.assertIn("complete", control.handle("provisions"))
        self.assertIsNone(memory.session.provisions.hungry)
        self.assertFalse(memory.session.provisions.needed)
        self.assertNotIn("eat bread", client.sent)

    def test_drink_request_requires_nonempty_inspection_without_drinking(self):
        memory, knowledge, pipeline, client, engine = setup()
        PlayerControl(memory=memory).handle("provisions drink")
        client.on_send.update({"inventory": ["You are carrying:", "a waterskin", PROMPT], "cast 'identify' waterskin": ["Object 'waterskin skin' is type drink_con, extra flags none.", PROMPT], "look in waterskin": ["It is empty.", PROMPT]})
        self.assertEqual([engine.step() for _ in range(3)], ["inventory", "cast 'identify' waterskin", "look in waterskin"])
        self.assertEqual(memory.session.provisions.request_status, "seeking")
        pipeline.receive(["It's about half-filled with a clear liquid."], "look in waterskin", origin="gameplay", prompt=PROMPT)
        self.assertEqual(engine.step(), "")
        self.assertEqual(memory.session.provisions.request_status, "complete")
        self.assertIsNone(memory.session.provisions.thirsty)
        self.assertNotIn("drink waterskin", client.sent)

    def test_request_selects_named_source_type_independent_of_needs(self):
        memory, knowledge, pipeline, client, engine = setup(("inventory",))
        state = memory.session.provisions
        state.request("food")
        state.thirsty = True
        state.inventory_status = "complete"
        # Only the requested food index may be read while seeking food.
        food = SimpleNamespace(source_id="food", kind="food", shop_id="missing", name="bread")
        supply = SimpleNamespace(sources=(food,), food=("food",), drink=("unexpected-drink",))
        result = SimpleNamespace(status="value", value=supply)
        knowledge.provision_supply = lambda: result
        knowledge.is_current = lambda value: value is result
        self.assertEqual(engine.provisions.choose().command, "")
        self.assertEqual(state.request_status, "seeking")

    def test_reissuing_request_retries_unreadable_inventory_but_status_does_not(self):
        memory, knowledge, pipeline, client, engine = setup(("inventory",))
        control = PlayerControl(memory=memory)
        control.handle("provisions food")
        client.on_send["inventory"] = ["You are blind.", PROMPT]
        self.assertEqual(engine.step(), "inventory")
        control.handle("provisions")
        self.assertEqual(engine.step(), "")
        control.handle("provisions food")
        self.assertEqual(engine.step(), "inventory")

    def test_search_roundtrips_with_session_and_legacy_defaults_remain_idle(self):
        state = ProvisionState()
        state.request("drink")
        session = PlaySession(provisions=state)
        restored = PlaySession.from_json(json.loads(json.dumps(session.to_review())))
        self.assertEqual((restored.provisions.requested_type, restored.provisions.request_status), ("drink", "seeking"))
        self.assertEqual(ProvisionState.from_json({}).request_status, "idle")
        for payload in ({"requested_type": "water", "request_status": "seeking"}, {"requested_type": "food", "request_status": "idle"}, {"request_status": "complete"}):
            with self.assertRaises(ValueError):
                ProvisionState.from_json(payload)

    def test_runtime_request_requires_logged_on_configured_character(self):
        session = RuntimeSession("Agent", None, lambda *args: None)
        session.account = SimpleNamespace(logged_on=False)
        with self.assertRaises(RuntimeOperationError) as caught:
            session.invoke("provisions food")
        self.assertEqual(caught.exception.code, "not_logged_on")
        session.agent = SimpleNamespace(account_name="account", character_name="Example")
        session.account = SimpleNamespace(logged_on=True, character=SimpleNamespace(name="Other"), auth=SimpleNamespace(account_name="account"))
        with self.assertRaises(RuntimeOperationError) as caught:
            session.invoke("provisions drink")
        self.assertEqual(caught.exception.code, "identity_mismatch")

    def test_explicit_food_search_buys_then_confirms_carried_type_before_completion(self):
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
        state.coins = 20
        client.on_send.update({"buy bread": ["You buy bread for 12 silver.", PROMPT], "inventory": ["You are carrying:", "bread", PROMPT], "cast 'identify' bread": ["Object 'bread' is type food, extra flags none.", PROMPT]})
        self.assertEqual(engine.step(), "buy bread")
        self.assertEqual(state.request_status, "seeking")
        self.assertEqual(engine.step(), "inventory")
        self.assertEqual(state.request_status, "seeking")
        self.assertEqual(engine.step(), "cast 'identify' bread")
        self.assertEqual(engine.step(), "")
        self.assertEqual(state.request_status, "complete")
        self.assertIsNone(state.hungry)
        self.assertNotIn("eat bread", client.sent)

    def test_checkpoint_restore_archives_search_without_reactivating_it(self):
        memory, account, agent, player, binding = _bound()
        memory.session.provisions.request("drink")
        restored, _ = RuntimeCheckpoint.capture(agent, memory).restore()
        self.assertEqual(restored.session.provisions.request_status, "idle")
        self.assertEqual(restored.prior_sessions[-1].provisions.request_status, "seeking")

    def test_new_request_replaces_deferred_type_after_control_is_acquired(self):
        memory, account, agent, player, binding = _bound()
        session = RuntimeSession("Agent", None, lambda *args: None)
        session.memory, session.account, session.agent, session.player = memory, account, agent, player
        session.host_session = SimpleNamespace(status=lambda: SimpleNamespace(owner="runtime"))
        session.control = PlayerControl(memory=memory, account=account)
        session._deferred_provisions = "food"
        self.assertEqual(session.invoke("provisions drink"), "Provisions drink: seeking.")
        self.assertIsNone(session._deferred_provisions)
        self.assertEqual(memory.session.provisions.requested_type, "drink")
