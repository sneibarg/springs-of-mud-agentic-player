import os
import sys
import unittest
import json

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge


class TestMemoryDiagnostics(unittest.TestCase):
    def test_operator_review_retains_distinct_records_and_deduplicates_considers(self):
        memory = WorkingMemory()
        memory.remember_player("Sam", room_name="Inn")
        memory.remember_player("Marcus", agentic=True)
        memory.note_aggressive("a wolf", room_name="Road")
        memory.remember_consider("goblin", ["You can kill a goblin naked and weaponless."], kind="mobile")
        review = json.loads(PlayerControl(memory=memory).handle("memory"))
        self.assertEqual(review["players"][0]["name"], "Sam")
        self.assertEqual(review["agentic_players"][0]["name"], "Marcus")
        self.assertTrue(review["aggressive_mobiles"][0]["aggressive"])
        self.assertEqual(len(review["considers"]), 1)
        self.assertEqual(review["considers"][0]["verdict"], "naked")

    def test_local_knowledge_checkpoint_has_no_remote_snapshot_identity(self):
        knowledge = WorldKnowledge()
        knowledge.remember_command("look", help_text="Observe.")
        snapshot = knowledge.to_checkpoint()
        self.assertFalse({"characterId", "characterName", "agentName"} & snapshot.keys())
        restored = WorldKnowledge.from_checkpoint(json.loads(json.dumps(snapshot)))
        self.assertEqual(restored.command_records(), knowledge.command_records())
        self.assertFalse(WorkingMemory().session.commands_observed)
