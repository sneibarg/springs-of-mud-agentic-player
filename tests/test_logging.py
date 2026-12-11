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
from som_agentic_player.net.rest.AuthClient import _default_post
from som_agentic_player.net.rest.AuthenticatedContext import AuthenticatedContext
from som_agentic_player.net.rest.KmClient import _default_request
from som_agentic_player.net.telnet.HostSession import HostSession
from som_agentic_player.net.telnet.TelnetClient import TelnetClient, TelnetConfig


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
        for name in ("", "som_agentic_player.client"):
            target = logging.getLogger(name)
            for handler in list(target.handlers):
                handler.close()
                target.removeHandler(handler)
            if name:
                target.setLevel(logging.NOTSET)
                target.propagate = True
        logging.getLogger().setLevel(logging.WARNING)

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

    def test_client_log_records_game_text_and_rest_payloads(self):
        class _Socket:
            def sendall(self, data):
                self.data = data

        class _Response:
            status_code = 200
            content = b"{}"
            text = "{\"ok\": true}"

            def json(self):
                return {"ok": True, "token": "jwt-value", "note": "Bearer jwt-value"}

        with tempfile.TemporaryDirectory() as tmp:
            configure_logging(tmp)
            try:
                client = TelnetClient(TelnetConfig("localhost"))
                client._sock = _Socket()
                client.send_line("look")
                client._text_buf = bytearray(b"[Hit Enter to continue]")
                client._emit_buffered_line()
                sent = []
                session = HostSession(AuthenticatedContext.from_json({"id": "account", "accountName": "sneibarg", "playerCharacterList": [{"id": "character", "name": "Janky", "level": 1}]}, auth_base_url="http://dragon:8169", jwt_token="jwt-value"), "Janky", telnet_host="localhost", telnet_port=6969, send_line=sent.append)
                session.feed_line("<10hp 10m 10mv>")
                session.send_manual("score")
                with patch("requests.request", return_value=_Response()) as request, patch("requests.post", return_value=_Response()) as post:
                    _default_request("POST", "http://dragon:9081/km/query", {"expression": "(a query)", "password": "s3cret"}, {"Authorization": "Bearer jwt-value"}, 5)
                    _default_post("http://dragon:8169/api/auth/login", {"accountName": "sneibarg", "password": "s3cret"}, 5)
                request.assert_called_once()
                post.assert_called_once()
                for handler in logging.getLogger("som_agentic_player.client").handlers:
                    handler.flush()
                client_log = Path(tmp, "client.log").read_text(encoding="utf-8")
                agent_log = Path(tmp, "agent.log").read_text(encoding="utf-8")
            finally:
                self._release_log_files()
        self.assertIn("send 'look'", client_log)
        self.assertIn("recv '[Hit Enter to continue]'", client_log)
        self.assertIn("recv '<10hp 10m 10mv>'", client_log)
        self.assertIn("send 'score'", client_log)
        self.assertIn("REST POST http://dragon:9081/km/query", client_log)
        self.assertIn("(a query)", client_log)
        self.assertIn("-> 200", client_log)
        self.assertIn('"ok": true', client_log)
        self.assertIn("REST POST http://dragon:8169/api/auth/login", client_log)
        self.assertNotIn("s3cret", client_log)
        self.assertNotIn("jwt-value", client_log)
        self.assertNotIn("Authorization", client_log)
        self.assertNotIn("send 'look'", agent_log)
        self.assertEqual(sent, ["score"])

    def test_log_directory_is_created_in_the_working_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            previous = os.getcwd()
            os.chdir(tmp)
            try:
                directory = _log_directory()
                path = configure_logging(directory)
                self.assertEqual(directory, os.path.join(tmp, "log"))
                self.assertTrue(os.path.isdir(directory))
                self.assertEqual(os.path.dirname(os.path.abspath(path)), os.path.abspath(directory))
                self.assertTrue(os.path.isfile(os.path.join(directory, "agent.log")))
                self.assertTrue(os.path.isfile(os.path.join(directory, "client.log")))
            finally:
                self._release_log_files()
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
