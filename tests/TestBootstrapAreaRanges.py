import unittest

from som_agentic_player.bootstrap.BootstrapExchange import BootstrapExchange
from som_agentic_player.channel.CommandChannel import PromptFrame
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from tests.TestServerOutputContract import CONTRACT
from tests import TestSessionKeepalive as keepalive_tests
from tests.test_session_evidence import _bootstrap


class TestBootstrapAreaRanges(unittest.TestCase):
    def test_all_server_area_ranges_map_without_review_or_invented_bounds(self):
        journal = EvidenceJournal()
        areas = [{"name": area["name"], "author": area["author"], "level_range": area["levels"]} for area in CONTRACT["areas"]]
        record = journal.append("listed_areas", origin="bootstrap", payload={"areas": areas}, transferable=True)
        plan = KmEvidenceAdapter("Player-account-Example").plan(record, journal)
        self.assertEqual(plan.status, "mapped")
        self.assertFalse(plan.unmapped)
        self.assertEqual(len(plan.expressions), len(areas) + 1)
        for area, expression in zip(areas, plan.expressions):
            if area["level_range"].lower() in {"all", "none", ""}:
                self.assertIn("(som-level-low (nil))", expression)
                self.assertIn("(som-level-high (nil))", expression)
            else:
                low, high = area["level_range"].replace("-", " ").split()
                self.assertIn(f"(som-level-low ({low})) (som-level-high ({high}))", expression)

    def test_numeric_variants_and_unknown_or_reversed_ranges(self):
        for levels in ("5 10", "1  5", " 5\t10 ", "5-10", "5 – 10"):
            with self.subTest(levels=levels):
                journal = EvidenceJournal()
                record = journal.append("listed_areas", origin="bootstrap", payload={"areas": [{"name": "Area", "level_range": levels}]}, transferable=True)
                plan = KmEvidenceAdapter("Player-a").plan(record, journal)
                self.assertEqual(plan.status, "mapped")
        for levels, status in (("IMP", "partial"), ("1 2 3", "partial"), ("5 1", "unsupported"), ("5-1", "unsupported")):
            with self.subTest(levels=levels):
                journal = EvidenceJournal()
                record = journal.append("listed_areas", origin="bootstrap", payload={"areas": [{"name": "Area", "level_range": levels}]}, transferable=True)
                plan = KmEvidenceAdapter("Player-a").plan(record, journal)
                self.assertEqual(plan.status, status)

    def test_complete_and_promptless_needs_notices_do_not_enter_review_during_exchange(self):
        bootstrap, client = _bootstrap()
        bootstrap.bootstrap()
        exchange = BootstrapExchange(bootstrap.channel, bootstrap.observations)
        journal = bootstrap.memory.session.evidence
        before = list(journal.review.active_ids())
        pending = list(journal.pending())
        for complete in (False, True):
            exchange._unsolicited(PromptFrame(("You are hungry.", "You are thirsty.", ""), complete, "<30hp 10m 10mv>" if complete else ""))
        self.assertEqual(journal.review.active_ids(), before)
        self.assertEqual(journal.pending(), pending)
        self.assertEqual(sum(record.payload.get("ignored_bootstrap_needs", False) for record in journal.records), 2)
        exchange._unsolicited(PromptFrame(("You are hungry.", "The healer utters the word 'fido'."), True, "<30hp 10m 10mv>"))
        reviewed = next(record for record in journal.records if record.observation_id in journal.review.active_ids() and record.observation_id not in before)
        self.assertEqual(reviewed.lines, ("The healer utters the word 'fido'.",))

    def test_idle_polling_ignores_needs_during_bootstrap_but_preserves_other_review(self):
        for status in ("collecting", "awaiting_acceptance", "blocked"):
            with self.subTest(status=status):
                keepalive, clock, client, memory = keepalive_tests.TestSessionKeepalive()._ready()
                memory.session.bootstrap.status = status
                pipeline = keepalive.observations
                pipeline.feed(["You are hungry."], "", origin="gameplay", complete=False)
                pipeline.feed(["You are thirsty."], "", origin="gameplay", prompt="<30hp 10m 10mv>")
                self.assertFalse(memory.session.evidence.review.active_ids())
                self.assertFalse(memory.session.evidence.pending())
                self.assertFalse(memory.session.observation_lines)
                unknown = pipeline.feed(["A mysterious bell rings."], "", origin="gameplay", prompt="<30hp 10m 10mv>")
                self.assertIn(unknown.observation_id, memory.session.evidence.review.active_ids())
        keepalive, clock, client, memory = keepalive_tests.TestSessionKeepalive()._ready()
        notice = keepalive.observations.feed(["You are hungry."], "", origin="gameplay", prompt="<30hp 10m 10mv>")
        self.assertIn(notice.observation_id, memory.session.evidence.review.active_ids())
