import copy
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

from som_agentic_player import AgentConfig
from som_agentic_player.knowledge.LevelGoal import LevelGoal


class TestAgentConfig(unittest.TestCase):
    def test_python_constructor_and_mapping_share_normalization(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            raw = {"auth": {"base_url": " http://auth/ ", "login_path": " /login "}, "telnet": {"host": " game ", "port": "6970", "replace_existing": "n"}, "api": {"agents_path": "custom/agents"}, "runtime": {"checkpoint_directory": "state"}, "connections": {"path": Path("profiles.json")}, "control": {"host": "LOCALHOST", "enabled": False}, "goal": {"level": 3}}
            original = copy.deepcopy(raw)
            mapped = AgentConfig.from_mapping(MappingProxyType(raw), base_directory=base)
            direct = AgentConfig(auth_base_url=" http://auth/ ", login_path=" /login ", telnet_host=" game ", telnet_port="6970", telnet_replace_existing="n", agents_path="custom/agents", checkpoint_directory=Path("state"), connections_path="profiles.json", control_host="LOCALHOST", control_enabled=False, level_goal=LevelGoal(3, "steady", 0), base_directory=base)
            self.assertEqual(mapped, direct)
            self.assertEqual(raw, original)
            self.assertEqual(mapped.checkpoint_directory, base / "state")
            self.assertEqual(mapped.connections_path, base / "profiles.json")
            self.assertFalse((base / "state").exists())

    def test_programmatic_defaults_do_not_select_checkout_files(self):
        direct = AgentConfig(auth_base_url="http://auth", login_path="/login")
        mapped = AgentConfig.from_mapping({"auth": {"base_url": "http://auth", "login_path": "/login"}})
        self.assertEqual(direct, mapped)
        self.assertIsNone(direct.base_directory)
        self.assertIsNone(direct.collection_path)
        self.assertIsNone(direct.connections_path)
        self.assertIsNone(direct.checkpoint_directory)
        self.assertEqual((direct.database, direct.collection_name), ("SOMDB", "Agents"))

    def test_yaml_keeps_legacy_paths_and_allows_explicit_disabling(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            resources = base / "resources"
            resources.mkdir()
            path = resources / "agent.yml"
            auth = "auth:\n  base_url: http://auth\n  login_path: /login\n"
            path.write_text(auth)
            config = AgentConfig.load(path)
            self.assertEqual(config.base_directory, base)
            self.assertEqual(config.connections_path, base / "resources/connections.json")
            self.assertEqual(config.collection_path, base / "resources/collections/SOMDB.Agents.json")
            self.assertEqual(config.checkpoint_directory, base / "state/checkpoints")
            self.assertTrue(config.control_enabled)
            path.write_text(auth + "connections:\n  path: null\nruntime:\n  checkpoint_directory: null\ncontrol:\n  enabled: false\n")
            config = AgentConfig.load(path)
            self.assertIsNone(config.connections_path)
            self.assertIsNone(config.checkpoint_directory)
            self.assertFalse(config.control_enabled)

    def test_relative_programmatic_paths_require_an_explicit_absolute_base(self):
        config = AgentConfig("http://auth", "/login")
        for field in ("collection_path", "connections_path", "checkpoint_directory"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "explicit base_directory"):
                replace(config, **{field: "relative/file"})
        with self.assertRaisesRegex(ValueError, "base_directory"):
            AgentConfig.from_mapping({"auth": {"base_url": "http://auth", "login_path": "/login"}}, base_directory="relative")
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory).resolve() / "host-state"
            self.assertEqual(replace(config, checkpoint_directory=destination).checkpoint_directory, destination)
            self.assertFalse(destination.exists())

    @unittest.skipUnless(os.name == "nt", "Windows drive-relative paths")
    def test_drive_relative_paths_cannot_fall_back_to_a_drive_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "drive-relative"):
                AgentConfig("http://auth", "/login", base_directory=Path(directory).resolve(), checkpoint_directory="Z:state")

    def test_all_construction_paths_reject_invalid_values(self):
        cases = [("auth_base_url", "auth", "base_url", None), ("telnet_port", "telnet", "port", True), ("telnet_port", "telnet", "port", 65536), ("telnet_port", "telnet", "port", 12.5), ("control_port", "control", "port", 0), ("control_enabled", "control", "enabled", "false"), ("control_host", "control", "host", "0.0.0.0"), ("initial_bootstrap", "bootstrap", "initial", 1), ("defer_bootstrap", "bootstrap", "defer", "no"), ("login_path", "auth", "login_path", "login"), ("telnet_replace_existing", "telnet", "replace_existing", "YesPlease"), ("checkpoint_directory", "runtime", "checkpoint_directory", ""), ("connections_path", "connections", "path", False), ("collection_name", "collection", "name", "Other"), ("km_query_path", "km", "query_path", None)]
        valid = AgentConfig("http://auth", "/login")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "agent.yml"
            import yaml
            for field, section, key, value in cases:
                with self.subTest(field=field, value=value):
                    raw = {"auth": {"base_url": "http://auth", "login_path": "/login"}}
                    raw.setdefault(section, {})[key] = value
                    with self.assertRaises(ValueError) as direct:
                        replace(valid, **{field: value})
                    with self.assertRaises(ValueError) as mapped:
                        AgentConfig.from_mapping(raw)
                    path.write_text(yaml.safe_dump(raw))
                    with self.assertRaises(ValueError) as loaded:
                        AgentConfig.load(path)
                    self.assertEqual(str(direct.exception), str(mapped.exception))
                    self.assertEqual(str(direct.exception), str(loaded.exception))

    def test_falsey_yaml_documents_are_not_misread_as_empty_mappings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "agent.yml"
            for text in ("[]", "false", "0", "''"):
                path.write_text(text)
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, "YAML mapping"):
                    AgentConfig.load(path)

    def test_url_errors_do_not_echo_embedded_credentials(self):
        for value in ("http://user:private-password@auth", "http://auth:bad", "http://auth?token=private-token"):
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                AgentConfig(value, "/login")
            self.assertNotIn("private", str(caught.exception))

    def test_direct_level_goal_is_validated_at_the_same_boundary(self):
        with self.assertRaisesRegex(ValueError, "goal.level"):
            AgentConfig("http://auth", "/login", level_goal=LevelGoal(0, "steady", 0))


if __name__ == "__main__":
    unittest.main()
