import json
import os
import sys
import threading
import unittest
from dataclasses import replace
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.bootstrap.KeepaliveCompletion import KeepaliveCompletion
from som_agentic_player.channel.CommandChannel import CommandChannel
from som_agentic_player.channel.PlayError import PromptTimeout
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.net.rest.OllamaClient import OllamaError
from som_agentic_player.net.telnet.TelnetClient import TelnetClient, TelnetConfig
from som_agentic_player.observe.ObservationPipeline import ObservationPipeline
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.session.SessionKeepalive import SessionKeepalive
from tests.test_evidence_handoff import _Player, _commands
from tests.test_gameplay_engine import _Clock, _QueueClient
from tests.test_session_evidence import _bootstrap
from tests.test_bootstrapper import _Model


_PROMPT = "<188hp 115m 142mv>"


class TestSessionKeepalive(unittest.TestCase):
    def _ready(self):
        clock = _Clock()
        client = _QueueClient()
        client.pending = [_PROMPT]
        client.on_send[""] = [_PROMPT]
        channel = CommandChannel(client, timeout_s=0.2, clock=clock, sleep=clock.sleep)
        channel.read_until_prompt()
        memory = WorkingMemory()
        observations = ObservationPipeline(memory, WorldKnowledge())
        return SessionKeepalive(channel, observations), clock, client, memory

    def test_enter_is_periodic_and_prompt_only_replies_do_not_create_handoff_work(self):
        keepalive, clock, client, memory = self._ready()
        clock.now = 29
        self.assertFalse(keepalive.tick())
        clock.now = 30
        self.assertTrue(keepalive.tick())
        self.assertFalse(keepalive.tick())
        clock.now = 60
        self.assertTrue(keepalive.tick())
        self.assertEqual(client.sent, ["", ""])
        self.assertFalse(client.pending)
        self.assertFalse(memory.session.evidence.pending())
        self.assertEqual(memory.session.last_prompt, _PROMPT)
        self.assertTrue(all(record.origin == "keepalive" and not record.transferable for record in memory.session.evidence.records))

    def test_normal_game_input_resets_the_idle_timer(self):
        keepalive, clock, client, memory = self._ready()
        client.on_send["help look"] = ["LOOK", "Look around.", _PROMPT]
        clock.now = 29
        keepalive.channel.exchange("help look")
        clock.now = 58
        self.assertFalse(keepalive.tick())
        clock.now = 59
        self.assertTrue(keepalive.tick())
        self.assertEqual(client.sent, ["help look", ""])

    def test_pending_or_timed_out_commands_are_not_overtaken(self):
        for pending in ("channel", "action", "fragment", "prompt", "disconnected"):
            with self.subTest(pending=pending):
                keepalive, clock, client, memory = self._ready()
                clock.now = 100
                if pending == "channel":
                    keepalive.channel.exchange_pending = True
                elif pending == "action":
                    memory.session.pending_action = PendingAction("look")
                elif pending == "fragment":
                    memory.session.observation_lines = ["Incomplete response"]
                elif pending == "prompt":
                    keepalive.channel.saw_prompt = False
                else:
                    client.connected = False
                self.assertFalse(keepalive.tick())
                self.assertEqual(client.sent, [])
        keepalive, clock, client, memory = self._ready()
        client.on_send[""] = []
        clock.now = 30
        with self.assertRaises(PromptTimeout):
            keepalive.tick()
        clock.now = 100
        self.assertFalse(keepalive.tick())
        self.assertEqual(client.sent, [""])

    def test_changed_identity_prevents_enter(self):
        keepalive, clock, client, memory = self._ready()
        clock.now = 30

        def invalid_identity():
            raise KmError("Connection identity changed")

        keepalive.validate = invalid_identity
        with self.assertRaises(KmError):
            keepalive.tick()
        self.assertEqual(client.sent, [])

    def test_healer_prompt_is_observed_before_the_empty_command_reply(self):
        keepalive, clock, client, memory = self._ready()
        client.pending = ["You are thirsty.", "You are hungry."]
        client.on_send[""] = ["The healer utters the word 'candusima'.", "You feel fully refreshed!", _PROMPT, _PROMPT]
        clock.now = 30
        self.assertTrue(keepalive.tick())
        self.assertFalse(client.pending)
        self.assertFalse(memory.session.observation_lines)
        self.assertEqual(client.sent, [""])
        self.assertEqual([record for record in memory.session.evidence.records if record.origin == "keepalive"][-1].lines, ())

    def test_enter_uses_the_telnet_clients_crlf_wire_format(self):
        clock = _Clock()
        client = TelnetClient(TelnetConfig("localhost"))
        wire = []

        def sendall(data):
            wire.append(data)
            client._feed(("\r\n" + _PROMPT + "\r\n").encode())

        client._sock = SimpleNamespace(sendall=sendall)
        client._feed((_PROMPT + "\r\n").encode())
        channel = CommandChannel(client, clock=clock, sleep=clock.sleep)
        channel.read_until_prompt()
        keepalive = SessionKeepalive(channel, ObservationPipeline(WorkingMemory(), WorldKnowledge()))
        clock.now = 30
        self.assertTrue(keepalive.tick())
        self.assertEqual(wire, [b"\r\n"])

    def test_slow_bootstrap_model_keeps_enter_and_observations_on_the_drive_thread(self):
        bootstrap, client = _bootstrap(defer=False)
        started, release = threading.Event(), threading.Event()
        drive_thread = threading.get_ident()
        model_threads = []
        sends = []
        original_send = client.send_line
        original_tick = bootstrap.keepalive.tick

        def answer(body):
            model_threads.append(threading.get_ident())
            if body["system"].splitlines()[0] == "help" and not started.is_set():
                started.set()
                if not release.wait(2):
                    raise AssertionError("Keepalive did not run while the model was blocked")
            return json.dumps({"categories": [], "commands": ["look", "help"], "missing": False, "topics": []})

        def send_line(command):
            sends.append((command, threading.get_ident()))
            original_send(command)
            if command == "" and sum(item[0] == "" for item in sends) == 2:
                release.set()

        def tick():
            if started.is_set() and not release.is_set():
                bootstrap.channel._clock.now += 31
            return original_tick()

        bootstrap._ollama = _Model(answer)
        bootstrap.keepalive.tick = tick
        client.send_line = send_line
        try:
            knowledge = bootstrap.bootstrap()
        finally:
            release.set()
        self.assertEqual([command for command, thread in sends], ["help", "commands", "help look", "", "", "help help", "areas", "who", "look"])
        self.assertTrue(all(thread == drive_thread for command, thread in sends))
        self.assertTrue(all(thread != drive_thread for thread in model_threads))
        self.assertEqual(knowledge.help_for("look").raw, "LOOK\nLook around.")
        self.assertEqual(bootstrap.memory.session.bootstrap.status, "awaiting_acceptance")

    def test_model_errors_are_preserved(self):
        keepalive, clock, client, memory = self._ready()
        failure = OllamaError("Model unavailable")

        def complete(request):
            raise failure

        with self.assertRaises(OllamaError) as caught:
            KeepaliveCompletion(SimpleNamespace(complete=complete), keepalive).complete({"user": "help"})
        self.assertIs(caught.exception, failure)

    def test_handoff_backlog_keeps_connection_active_without_repeating_assertions(self):
        keepalive, clock, client, memory = self._ready()
        player = _Player()
        player.after = lambda: setattr(clock, "now", clock.now + 6)
        record = _commands(memory, [f"command{index}" for index in range(40)])
        handoff = EvidenceHandoff(memory, player, validate=lambda: None, clock=clock)
        handoff.policy = replace(handoff.policy, max_expressions=1)
        engine = GameplayEngine(keepalive.channel, memory, WorldKnowledge(), None, handoff=handoff)
        for attempt in range(50):
            result = engine.maintain(reason="query")
            if result.status == "synchronized":
                break
        self.assertEqual(result.status, "synchronized")
        self.assertEqual(len(player.calls), 41)
        self.assertEqual(len({expression for expression, timeout in player.calls}), 41)
        self.assertGreaterEqual(len(client.sent), 7)
        self.assertTrue(all(command == "" for command in client.sent))
        self.assertEqual(memory.session.evidence.accepted_ids, {record.observation_id})
        self.assertFalse(client.pending)

    def test_shutdown_does_not_send_enter(self):
        keepalive, clock, client, memory = self._ready()
        _commands(memory, ["look"])
        handoff = EvidenceHandoff(memory, _Player(), validate=lambda: None, clock=clock)
        engine = GameplayEngine(keepalive.channel, memory, WorldKnowledge(), None, handoff=handoff)
        clock.now = 60
        engine.maintain(reason="shutdown")
        self.assertEqual(client.sent, [])

    def test_all_blocked_handoff_still_runs_the_idle_keepalive(self):
        keepalive, clock, client, memory = self._ready()
        record = memory.session.evidence.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
        handoff = EvidenceHandoff(memory, _Player(), validate=lambda: None, clock=clock)
        handoff.state.blocked[record.observation_id] = "No KM mapping for players"
        engine = GameplayEngine(keepalive.channel, memory, WorldKnowledge(), None, handoff=handoff)
        clock.now = 30
        result = engine.maintain()
        self.assertEqual(result.status, "blocked")
        self.assertEqual(client.sent, [""])
        self.assertFalse(memory.session.evidence.accepted_ids)
