import json
import unittest

from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.memory.PlaySession import PlaySession
from tests.test_bootstrapper import _Model
from tests.test_evidence_handoff import _Player
from tests.test_session_evidence import _bootstrap


class TestBootstrapAcceptanceScope(unittest.TestCase):
    def test_raw_and_model_bootstrap_complete_after_supported_facts_are_accepted(self):
        for defer in (True, False):
            with self.subTest(defer=defer):
                model = _Model(lambda body: json.dumps({"categories": [{"name": "information", "commands": ["look", "help"]}], "commands": ["look", "help"], "missing": False, "topics": [], "items": [{"name": "pit", "source": "object"}]}))
                player = _Player()
                bootstrap, client = _bootstrap(defer=defer, model=model, player=player, replies={"look": ["Temple", "A quiet temple.", "[Exits: none]", "    A pit for sacrifices is in front of the altar.", "Friend is here."], "who": ["[1 human Mag] Example the agent", "[1 human Mag] Friend the visitor", "Players found: 2"]})
                knowledge = bootstrap.bootstrap()
                session = bootstrap.memory.session
                journal = session.evidence
                roster = next(record for record in journal.records if record.kind == "players")
                self.assertTrue(session.bootstrap.stages["who"])
                self.assertTrue(knowledge.player_named("Example").self_character)
                self.assertFalse(roster.transferable)
                self.assertIn(roster.observation_id, journal.review.active_ids())
                self.assertNotIn(roster.observation_id, session.bootstrap.required_ids)
                room = next(record for record in journal.records if record.kind == "room")
                self.assertEqual(room.payload["beings"][0]["kind"], "player")
                self.assertIn(room.observation_id, session.bootstrap.required_ids)
                if not defer:
                    enrichment = next(record for record in journal.records if record.kind == "model_enrichment" and record.command == "look")
                    self.assertTrue(enrichment.payload["applied"])
                    self.assertFalse(enrichment.transferable)
                    self.assertIn(enrichment.observation_id, journal.review.active_ids())
                    self.assertNotIn(enrichment.observation_id, session.bootstrap.required_ids)
                handoff = EvidenceHandoff(bootstrap.memory, player, validate=lambda: None)
                for attempt in range(30):
                    result = handoff.tick(reason="bootstrap")
                    if session.bootstrap.status == "complete":
                        break
                self.assertEqual(session.bootstrap.status, "complete")
                self.assertEqual(result.status, "synchronized")
                self.assertTrue(set(session.bootstrap.required_ids) <= journal.accepted_ids)
                self.assertNotIn(roster.observation_id, journal.accepted_ids)
                self.assertFalse(journal.pending())
                introduced = [record for record in journal.records if record.kind == "character"]
                self.assertEqual(sorted(record.payload["name"] for record in introduced), ["Example", "Friend"])
                self.assertTrue(all(record.transferable and record.observation_id in session.bootstrap.required_ids and record.observation_id in journal.accepted_ids for record in introduced))
                self.assertTrue(any(expression.startswith("(*Player-account-Example now-has (som-character-class (") and "(som-character-race (" in expression for expression, timeout in player.calls))
                self.assertEqual(sum("(som-bootstrap (t))" in expression for expression, timeout in player.calls), 1)
                handoff.tick(reason="bootstrap")
                self.assertEqual(sum("(som-bootstrap (t))" in expression for expression, timeout in player.calls), 1)
                restored = PlaySession.from_json(json.loads(json.dumps(session.to_review())))
                self.assertEqual(restored.bootstrap.status, "complete")
                self.assertNotIn(roster.observation_id, restored.evidence.accepted_ids)
                self.assertIn(roster.observation_id, restored.evidence.review.active_ids())
                if not defer:
                    self.assertIn(enrichment.observation_id, restored.evidence.review.active_ids())

    def test_command_enrichment_is_still_required_and_not_acknowledged_on_failure(self):
        model = _Model(lambda body: json.dumps({"categories": [{"name": "information", "commands": ["look", "help"]}], "commands": ["look", "help"], "missing": False, "topics": [], "items": []}))
        player = _Player()
        bootstrap, client = _bootstrap(defer=False, model=model, player=player)
        bootstrap.bootstrap()
        journal = bootstrap.memory.session.evidence
        command_lessons = [record for record in journal.records if record.kind == "model_enrichment" and record.command in {"categories", "commands"} and record.payload["applied"]]
        self.assertTrue(command_lessons)
        self.assertTrue(all(record.transferable and record.observation_id in bootstrap.memory.session.bootstrap.required_ids for record in command_lessons))
        player.fail_at = len(player.calls) + 1
        handoff = EvidenceHandoff(bootstrap.memory, player, validate=lambda: None)
        self.assertEqual(handoff.tick(reason="bootstrap").status, "failed")
        self.assertNotEqual(bootstrap.memory.session.bootstrap.status, "complete")
        self.assertFalse(any("(som-bootstrap (t))" in expression for expression, timeout in player.calls))
