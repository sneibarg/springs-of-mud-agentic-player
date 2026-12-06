import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.km.KmSyntax import command_frame, seq
from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.rest.KmClient import KmClient
from som_agentic_player.net.rest.KmPlayer import KmPlayer


class TestReadableCommandFrames(unittest.TestCase):
    def test_command_symbols_are_readable_and_indexed_in_server_order(self):
        journal = EvidenceJournal(stream_id="bootstrap")
        record = journal.append("commands", origin="gameplay", payload={"available": ["affects", "scan", "where", "delete"]}, transferable=True)
        plan = KmEvidenceAdapter("Player-account-Janky").plan(record, journal)
        expected = []
        for name, expression in zip(("affects", "scan", "where", "delete"), plan.expressions):
            subject = expression.split()[0][1:]
            self.assertRegex(subject, rf"^\*som-known-command-{name}--[0-9a-f]{{24}}$")
            self.assertIn("(instance-of (Som-Known-Command))", expression)
            expected.append(subject)
        self.assertIn(seq(expected), plan.expressions[-1])
        self.assertIn('(som-command-name ("where"))', plan.expressions[2])
        self.assertIn('(som-command-name ("delete"))', plan.expressions[3])
        self.assertEqual(KmEvidenceAdapter("Player-account-Janky").plan(record, journal), plan)

    def test_scope_separates_players_and_reuses_commands_across_observation_revisions(self):
        base = command_frame("Player-a", "scan", "stream:1")
        self.assertEqual(base, command_frame("*Player-a", "scan", "stream:1"))
        self.assertEqual(base, command_frame("Player-a", "scan"))
        self.assertNotEqual(base, command_frame("Player-b", "scan", "stream:1"))
        for observation in ("other:1", "stream:2"):
            self.assertEqual(base, command_frame("Player-a", "scan", observation))

    def test_punctuation_unicode_and_escape_like_names_remain_safe_and_distinct(self):
        names = ("!", "_21", "a b", "a_20b", "\u00e9", "e", "delete) (bad", "a:b", "a_b")
        frames = [command_frame("Player-a", name, "stream:1") for name in names]
        self.assertEqual(len(set(frames)), len(names))
        for subject in frames:
            self.assertRegex(subject, r"^\*[A-Za-z0-9_-]+$")
        self.assertTrue(frames[0].startswith("*som-known-command-_21--"))
        self.assertTrue(frames[1].startswith("*som-known-command-_5f21--"))

    def test_invalid_identity_is_rejected(self):
        for player, name, observation in (("Global", "scan", "s:1"), ("Player-a", "", "s:1"), ("Player-a", None, "s:1"), ("Player-a", "scan", "")):
            with self.subTest(player=player, name=name, observation=observation), self.assertRaises(ValueError):
                command_frame(player, name, observation)

    def test_handoff_posts_command_assertions_only_to_the_owning_player_situation(self):
        calls = []

        def request(method, url, **kwargs):
            calls.append((method, url, kwargs["json"]))
            return SimpleNamespace(status_code=200, content=b"{}", json=lambda: {"ok": True, "answer": "t", "errors": []})

        client = KmClient("http://km.invalid", request=request)
        memory = WorkingMemory()
        record = memory.session.evidence.append("commands", origin="gameplay", payload={"available": ["affects", "scan"]}, transferable=True)
        player = KmPlayer(client, "sneibarg", "Janky")
        result = EvidenceHandoff(memory, player, validate=lambda: None).tick(reason="bootstrap")
        self.assertEqual(result.status, "synchronized")
        expected = KmEvidenceAdapter(player.name).plan(record, memory.session.evidence).expressions
        self.assertEqual([body["expression"] for _, _, body in calls], list(expected))
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(method == "POST" and url == "http://km.invalid/km/players/Player-sneibarg-Janky/assertions" for method, url, _ in calls))
