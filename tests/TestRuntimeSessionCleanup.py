import unittest
from unittest.mock import Mock

from som_agentic_player.channel.PlayError import PlayError
from som_agentic_player.runtime.RuntimeSession import RuntimeSession


class TestRuntimeSessionCleanup(unittest.TestCase):
    def test_disabling_local_checkpoints_does_not_disable_km_export(self):
        from tests.test_runtime_persistence import _saving
        from tests.test_evidence_handoff import _channel
        from som_agentic_player.play.GameplayEngine import GameplayEngine
        from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
        from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge

        memory, account, agent, player, binding = _saving()
        session = RuntimeSession(agent.name, object(), Mock())
        session.memory = memory
        session.engine = GameplayEngine(_channel(account.session.client), memory, WorldKnowledge(), None, player=binding, handoff=EvidenceHandoff(memory, binding, validate=binding.guard))
        self.assertIsNone(session.persistence)
        session._attach()
        session.maintain("idle")
        self.assertEqual(memory.session.km_save.status, "saved")
        player.save.assert_called_once()

    def test_every_cleanup_runs_even_after_multiple_failures(self):
        session = RuntimeSession("Example", object(), Mock())
        session._opened = True
        session.maintain = Mock(side_effect=PlayError("checkpoint failed"))
        session.control = Mock()
        session.output = Mock()
        session.output.close.side_effect = OSError("file failure")
        session.account = Mock()
        self.assertEqual(session.close(), ("shutdown maintenance: PlayError", "output: OSError"))
        session.control.stop.assert_called_once()
        session.output.close.assert_called_once()
        session.account.close.assert_called_once()
        self.assertEqual(session.close(), ())
        session.account.close.assert_called_once()

    def test_local_checkpoint_attempt_survives_handoff_failure(self):
        session = RuntimeSession("Example", object(), Mock())
        session.engine = Mock()
        session.engine.maintain.side_effect = PlayError("handoff failed")
        session.persistence = Mock()
        with self.assertRaises(PlayError):
            session.maintain("shutdown")
        session.persistence.maintain.assert_called_once_with(reason="shutdown")


if __name__ == "__main__":
    unittest.main()
