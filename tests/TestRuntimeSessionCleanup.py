import unittest
from unittest.mock import Mock

from som_agentic_player.play.PlayError import PlayError
from som_agentic_player.runtime.RuntimeSession import RuntimeSession


class TestRuntimeSessionCleanup(unittest.TestCase):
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
