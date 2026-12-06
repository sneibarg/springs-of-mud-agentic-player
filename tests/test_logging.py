import logging
import os
import sys
import tempfile
import unittest
import io
from contextlib import redirect_stderr
from unittest.mock import patch
from pathlib import Path


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.main import _log_directory, configure_logging
from som_agentic_player.bootstrap.BootstrapLogging import enable_console_logging


class TestLogging(unittest.TestCase):
    def test_embedded_bootstrap_has_an_idempotent_info_console_sink(self):
        runtime = logging.getLogger("som_agentic_player")
        output = io.StringIO()
        with patch.object(runtime, "handlers", []), patch.object(runtime, "level", logging.WARNING), patch.object(runtime, "propagate", False), redirect_stderr(output):
            enable_console_logging()
            enable_console_logging()
            logging.getLogger("som_agentic_player.bootstrap.Bootstrapper").info("Bootstrap parsed 24 available commands.")
            self.assertEqual(len(runtime.handlers), 1)
        self.assertEqual(output.getvalue().count("Bootstrap parsed 24 available commands."), 1)

    def test_bootstrap_fallback_yields_to_a_later_host_console_handler(self):
        runtime = logging.getLogger("som_agentic_player")
        output = io.StringIO()
        with patch.object(runtime, "handlers", []), patch.object(runtime, "level", logging.WARNING), patch.object(runtime, "propagate", False), redirect_stderr(output):
            enable_console_logging()
            runtime.addHandler(logging.StreamHandler(output))
            runtime.info("Host logging is active.")
        self.assertEqual(output.getvalue().count("Host logging is active."), 1)

    def tearDown(self):
        self._release_log_files()

    def _release_log_files(self):
        root = logging.getLogger()
        for handler in list(root.handlers):
            handler.close()
            root.removeHandler(handler)
        root.setLevel(logging.WARNING)

    def test_startup_writes_an_info_log_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = configure_logging(tmp)
            try:
                logging.getLogger("som_agentic_player.bootstrap.Bootstrapper").info("Reading areas, players, and the current room.")
                for handler in logging.getLogger().handlers:
                    handler.flush()
                text = Path(path).read_text(encoding="utf-8")
            finally:
                self._release_log_files()
        self.assertEqual(os.path.basename(path), "agent.log")
        self.assertIn("Log file", text)
        self.assertIn("[INFO]", text)
        self.assertIn("som_agentic_player.bootstrap.Bootstrapper", text)
        self.assertIn("Reading areas, players, and the current room.", text)

    def test_log_directory_sits_beside_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(_log_directory(os.path.join(tmp, "resources", "agent.yml")), os.path.join(tmp, "log"))
            self.assertEqual(_log_directory(os.path.join(tmp, "agent.yml")), os.path.join(tmp, "log"))


if __name__ == "__main__":
    unittest.main()
