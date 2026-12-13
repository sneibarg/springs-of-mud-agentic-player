import unittest

from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.km.KmSyntax import area_frame, seq
from som_agentic_player.knowledge.PlayerSituation import PlayerSituation
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from tests.TestServerOutputContract import CONTRACT


class TestReadableAreaFrames(unittest.TestCase):
    def test_entire_server_catalog_uses_readable_symbols_in_catalog_order(self):
        areas = [{"name": area["name"], "author": area["author"], "level_range": area["levels"]} for area in CONTRACT["areas"]]
        journal = EvidenceJournal(stream_id="catalog")
        record = journal.append("listed_areas", origin="bootstrap", payload={"areas": areas}, transferable=True)
        plan = KmEvidenceAdapter("Player-sneibarg-Janky").plan(record, journal)
        self.assertEqual(plan.status, "mapped")
        subjects = [area_frame("Player-sneibarg-Janky", area["name"]) for area in areas]
        for subject, expression in zip(subjects, plan.expressions):
            self.assertTrue(expression.startswith("(" + subject + " now-has "))
            self.assertRegex(subject, r"^\*som-area-[a-z0-9-]+--[0-9a-f]{24}$")
            self.assertIn("(instance-of (Som-Area))", expression)
        self.assertEqual(len(set(subjects)), len(areas))
        self.assertIn(seq(subjects), plan.expressions[-1])
        self.assertTrue(area_frame("Player-sneibarg-Janky", "In the Air").startswith("*som-area-in-the-air--"))
        self.assertTrue(area_frame("Player-sneibarg-Janky", "Miden'nir").startswith("*som-area-miden-nir--"))
        self.assertTrue(area_frame("Player-sneibarg-Janky", "Astral/Githyanki").startswith("*som-area-astral-githyanki--"))

    def test_identity_is_stable_across_catalog_revisions_and_streams(self):
        subjects = []
        for stream in ("first", "second"):
            journal = EvidenceJournal(stream_id=stream)
            adapter = KmEvidenceAdapter("Player-a")
            for author in ("First", "Second"):
                record = journal.append("listed_areas", origin="bootstrap", payload={"areas": [{"name": "Temple of Mota", "author": author, "level_range": "1-5"}]}, transferable=True)
                plan = adapter.plan(record, journal)
                subjects.append(plan.expressions[0].split()[0][1:])
        self.assertEqual(set(subjects), {area_frame("Player-a", "Temple of Mota")})
        self.assertEqual(subjects[0], area_frame("*Player-a", "  TEMPLE OF MOTA  "))
        self.assertNotEqual(subjects[0], area_frame("Player-b", "Temple of Mota"))

    def test_colliding_slugs_unicode_and_untrusted_names_remain_distinct_and_safe(self):
        names = ("a-b", "a b", "a_b", "a/b", "é", "e", "神殿", "!", "delete) (bad", "long" * 100, "long" * 101)
        subjects = [area_frame("Player-a", name) for name in names]
        self.assertEqual(len(set(subjects)), len(names))
        for subject in subjects:
            self.assertRegex(subject, r"^\*[A-Za-z0-9_-]+$")
            self.assertLessEqual(len(subject), 116)
        for player, name in (("Global", "Temple"), ("Player-a", ""), ("Player-a", "  "), ("Player-a", None)):
            with self.subTest(player=player, name=name), self.assertRaises(ValueError):
                area_frame(player, name)

    def test_stable_area_refresh_explicitly_clears_absent_author_and_bounds(self):
        journal = EvidenceJournal()
        adapter = KmEvidenceAdapter("Player-a")
        first = journal.append("listed_areas", origin="bootstrap", payload={"areas": [{"name": "Temple", "author": "Romy", "level_range": "1-5"}]}, transferable=True)
        second = journal.append("listed_areas", origin="bootstrap", payload={"areas": [{"name": "Temple", "level_range": "All"}]}, transferable=True)
        before, after = adapter.plan(first, journal), adapter.plan(second, journal)
        self.assertEqual(before.expressions[0].split()[0], after.expressions[0].split()[0])
        self.assertIn("(som-area-author (nil))", after.expressions[0])
        self.assertIn("(som-level-low (nil)) (som-level-high (nil))", after.expressions[0])
        self.assertNotIn("som-explored", after.expressions[0])

    def test_loading_explicitly_cleared_area_metadata_keeps_unknown_bounds(self):
        subject = area_frame("Player-a", "Temple")
        text = f'(in-situation *Player-a (*Player-a has (som-area ((:seq {subject}))))) (in-situation *Player-a ({subject} has (som-area-name ("Temple")) (som-area-author (nil)) (som-level-low (nil)) (som-level-high (nil))))'
        knowledge = WorldKnowledge()
        knowledge.apply_situation(PlayerSituation.from_text("Player-a", text))
        self.assertEqual(knowledge.area_named("Temple").author, "")
        self.assertEqual(knowledge.area_named("Temple").level_range, "")
