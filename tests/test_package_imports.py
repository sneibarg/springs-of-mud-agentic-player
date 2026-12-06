import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TestPackageImports(unittest.TestCase):
    def _run(self, arguments, directory):
        environment = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, *arguments], cwd=directory, env=environment, capture_output=True, text=True, timeout=30)

    def test_imports_coexist_with_host_packages_without_startup_effects(self):
        script = '''
import importlib
import logging
import pathlib
import pkgutil
import socket
import sys
import threading
import types
from unittest.mock import patch

names = ("agent", "control", "net", "memory", "play", "prompt", "util", "cli", "main")
host_modules = {name: types.ModuleType(name) for name in names}
sys.modules.update(host_modules)
paths = list(sys.path)
handlers = list(logging.getLogger().handlers)
level = logging.getLogger().level
threads = threading.enumerate()
with patch.object(socket, "socket", side_effect=AssertionError("socket opened")), patch.object(threading.Thread, "start", side_effect=AssertionError("thread started")), patch.object(logging, "basicConfig", side_effect=AssertionError("logging configured")):
    import som_agentic_player
    from som_agentic_player import Agent, AgentConfig, AgentRegistry, AgentRuntime, AuthenticatedContext, HostSession
    from som_agentic_player.agent.Agent import Agent as InternalAgent
    assert Agent is InternalAgent
    config = AgentConfig.from_mapping({"auth": {"base_url": "http://auth", "login_path": "/login"}})
    assert config.connections_path is None and config.checkpoint_directory is None
    runtime = AgentRuntime("example", config, credentials_provider=lambda account: "unused-password")
    context = AuthenticatedContext.from_json({"id": "account-id", "accountName": "account", "playerCharacterList": []}, auth_base_url="http://auth", jwt_token="unused-token")
    assert "unused-token" not in repr(context)
    playing = AuthenticatedContext.from_json({"id": "account-id", "accountName": "account", "playerCharacterList": [{"id": "character-id", "name": "Example"}]}, auth_base_url="http://auth")
    host = HostSession(playing, "Example", telnet_host="game", telnet_port=6969, send_line=lambda line: (_ for _ in ()).throw(AssertionError("command sent")))
    embedded = AgentRuntime("example", config, host_session=host)
    assert embedded.status().command_owner == "manual"
    assert runtime.status().state == "created"
    assert runtime.join(0) is None
    for module in pkgutil.walk_packages(som_agentic_player.__path__, som_agentic_player.__name__ + "."):
        importlib.import_module(module.name)
assert sys.path == paths
assert logging.getLogger().handlers == handlers
assert logging.getLogger().level == level
assert threading.enumerate() == threads
assert all(sys.modules[name] is value for name, value in host_modules.items())
assert not list(pathlib.Path.cwd().iterdir())
'''
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(["-c", script], directory)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_namespaced_and_legacy_launchers_show_help(self):
        with tempfile.TemporaryDirectory() as directory:
            for arguments in (["-m", "som_agentic_player", "--help"], ["-m", "som_agentic_player.main", "--help"], ["-m", "som_agentic_player.cli", "--help"], ["-m", "main", "--help"], [str(ROOT / "src" / "main.py"), "--help"], ["-m", "cli", "--help"]):
                with self.subTest(arguments=arguments):
                    result = self._run(arguments, directory)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("usage:", result.stdout)
                    self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
