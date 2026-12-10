import os
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.observe.OutputFrame import OutputFrame
from som_agentic_player.text.OutputPatterns import OUTPUT_PATTERNS, lambda_match, match_output
from tests.test_gameplay_engine import _QueueClient, _engine


class TestOutputMatching(unittest.TestCase):
    def test_named_captures_and_optional_groups(self):
        self.assertEqual(lambda_match(r"(?P<name>\w+)(?:=(?P<value>\d+))?", "goblin", method="fullmatch"), {"name": "goblin", "value": None})
        self.assertEqual(lambda_match(r"(?P<name>\w+)=(?P<value>\d+)", "hp=20", method="fullmatch"), {"name": "hp", "value": "20"})

    def test_capture_free_and_empty_captures_are_successes(self):
        self.assertEqual(lambda_match(r"rain", "rain"), {})
        self.assertEqual(lambda_match(r"(?P<empty>)", ""), {"empty": ""})
        self.assertIsNone(lambda_match(r"rain", "sun"))
        self.assertEqual(match_output("consider_even", "The perfect match!"), {})

    def test_matching_modes_flags_and_compiled_patterns(self):
        self.assertEqual(lambda_match(r"(?P<value>rain)", "It starts to RAIN.", flags=re.IGNORECASE), {"value": "RAIN"})
        self.assertIsNone(lambda_match(r"rain", "It starts to rain.", method="match"))
        self.assertIsNone(lambda_match(r"rain", "raining", method="fullmatch"))
        self.assertEqual(lambda_match(re.compile(r"(?P<value>rain)", re.IGNORECASE), "RAIN"), {"value": "RAIN"})
        with self.assertRaises(ValueError):
            lambda_match(re.compile("rain"), "rain", flags=re.IGNORECASE)
        with self.assertRaises(ValueError):
            lambda_match("rain", "rain", method="findall")
        with self.assertRaises(re.error):
            lambda_match("[", "rain")

    def test_overlapping_rules_and_duplicate_lines_keep_separate_captures(self):
        lines = ["  a goblin is DEAD!!  ", "a goblin is DEAD!!", ""]
        frame = OutputFrame(lines)
        lines.clear()
        self.assertEqual(frame.lines, ("  a goblin is DEAD!!  ", "a goblin is DEAD!!", ""))
        for matches in frame.matches[:2]:
            self.assertEqual(matches["death"], {"name": "a goblin"})
            self.assertEqual(matches["outcome"], {})
        self.assertEqual([entry["index"] for entry in frame.to_review()], [0, 1])
        review = frame.to_review()
        review[0]["rules"]["death"]["name"] = "changed"
        self.assertEqual(frame.matches[0]["death"]["name"], "a goblin")

    def test_custom_rules_preserve_colliding_group_names(self):
        patterns = {"first": (r"(?P<name>Marcus) .+", 0, "fullmatch"), "second": (r".+ (?P<name>arrives)\.", 0, "fullmatch"), "predicate": (r"arrives", 0, "search")}
        frame = OutputFrame(["Marcus arrives."], patterns=patterns)
        self.assertEqual(frame.matches[0], {"first": {"name": "Marcus"}, "second": {"name": "arrives"}, "predicate": {}})
        self.assertEqual(OutputFrame(["Marcus arrives."], patterns={}).matches, ({},))

    def test_new_rule_is_evaluated_after_closing_prompt_at_every_split(self):
        lines = ["A distant bell tolls.", "You receive 25 experience points.", "A distant bell tolls."]
        for cut in range(len(lines) + 1):
            with self.subTest(cut=cut), patch.dict(OUTPUT_PATTERNS, {"bell": (r"A distant (?P<object>bell) tolls\.", 0, "fullmatch")}):
                engine = _engine(_QueueClient(), None, goal=False)
                observations = engine.observations
                observations.feed(lines[:cut], "", origin="gameplay", complete=False)
                self.assertFalse(any(record.kind == "experience" for record in engine.memory.session.evidence.records))
                record = observations.feed(lines[cut:], "", origin="gameplay", prompt="<20hp 100m 100mv>")
                matches = record.payload["matches"]
                self.assertEqual([(entry["index"], entry["rules"]["bell"]["object"]) for entry in matches if "bell" in entry["rules"]], [(0, "bell"), (2, "bell")])
                self.assertEqual(record.payload["events"][0]["kind"], "unclassified")
                self.assertEqual(len([item for item in engine.memory.session.evidence.records if item.kind == "experience"]), 1)
                self.assertFalse(engine.memory.session.observation_lines)

    def test_help_candidates_never_apply_live_feedback(self):
        engine = _engine(_QueueClient(), None, goal=False)
        record = engine.observations.receive(["You receive 25 experience points.", "a goblin is DEAD!!"], "help kill", origin="bootstrap", prompt="<20hp 100m 100mv>")
        self.assertIn("experience", record.payload["matches"][0]["rules"])
        self.assertEqual([event["kind"] for event in record.payload["events"]], ["command_output", "command_output"])
        self.assertFalse(any(item.kind == "experience" for item in engine.memory.session.evidence.records))

    def test_quoted_refusals_keep_all_candidates_without_blocking_commands(self):
        engine = _engine(_QueueClient(), None, goal=False)
        record = engine.observations.receive(["Marcus says 'You cannot go north.'"], "north", origin="gameplay", prompt="<20hp 100m 100mv>")
        rules = record.payload["matches"][0]["rules"]
        self.assertIn("speech", rules)
        self.assertIn("movement_refusal", rules)
        self.assertEqual(record.payload["events"][0]["kind"], "utterance")
        self.assertFalse(any(item.kind == "action_feedback" for item in engine.memory.session.evidence.records))
