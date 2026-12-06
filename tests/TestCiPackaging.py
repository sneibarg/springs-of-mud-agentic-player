import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ci.artifacts import digest, read_artifacts
from ci.build_package import package_version, stage_source, versioned_project
from ci.publish_package import main as publish_main, publication_credentials, publication_files, repository_url


class TestCiPackaging(unittest.TestCase):
    def test_maven_credentials_support_namespaces_and_xml_escaping(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            settings = Path(directory) / "settings.xml"
            for namespace in ("", ' xmlns="http://maven.apache.org/SETTINGS/1.2.0"'):
                settings.write_text(f'<settings{namespace}><servers><server><id>other</id><username>wrong</username><password>wrong</password></server><server><id>nexus-releases</id><username>publisher</username><password>a&amp;b</password></server></servers></settings>', encoding="utf-8")
                self.assertEqual(publication_credentials(settings, "nexus-releases"), ("publisher", "a&b"))
                with self.assertRaises(ValueError):
                    publication_credentials(settings, "missing")

    def test_explicit_credentials_are_fallback_when_settings_unavailable(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TWINE_USERNAME": "explicit", "TWINE_PASSWORD": "secret"}, clear=True):
            settings = Path(directory) / "missing.xml"
            self.assertEqual(publication_credentials(settings, "nexus-releases"), ("explicit", "secret"))
            del os.environ["TWINE_PASSWORD"]
            with self.assertRaises(ValueError):
                publication_credentials(settings, "nexus-releases")

    def test_maven_credentials_take_precedence_over_complete_or_partial_twine_bindings(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "settings.xml"
            settings.write_text('<settings><servers><server><id>nexus-releases</id><username>maven-user</username><password>maven-password</password></server></servers></settings>', encoding="utf-8")
            for environment in ({"TWINE_USERNAME": "other", "TWINE_PASSWORD": "other-password"}, {"TWINE_USERNAME": "other"}, {"TWINE_PASSWORD": "other-password"}):
                with patch.dict(os.environ, environment, clear=True):
                    self.assertEqual(publication_credentials(settings, "nexus-releases"), ("maven-user", "maven-password"))

    def test_twine_fallback_when_maven_settings_cannot_provide_credentials(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TWINE_USERNAME": "fallback-user", "TWINE_PASSWORD": "fallback-password"}, clear=True):
            settings = Path(directory) / "settings.xml"
            for content in ("<settings>malformed", "<settings/>", '<settings><servers><server><id>nexus-releases</id><username>publisher</username><password>{encrypted}</password></server></servers></settings>'):
                settings.write_text(content, encoding="utf-8")
                self.assertEqual(publication_credentials(settings, "nexus-releases"), ("fallback-user", "fallback-password"))

    def test_maven_environment_references_and_unusable_settings(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"NEXUS_USER": "publisher", "NEXUS_PASSWORD": "secret"}, clear=True):
            settings = Path(directory) / "settings.xml"
            settings.write_text('<settings><servers><server><id>custom</id><username>${env.NEXUS_USER}</username><password>${env.NEXUS_PASSWORD}</password></server></servers></settings>', encoding="utf-8")
            self.assertEqual(publication_credentials(settings, "custom"), ("publisher", "secret"))
            del os.environ["NEXUS_PASSWORD"]
            with self.assertRaises(ValueError):
                publication_credentials(settings, "custom")
            for password in ("", "{encrypted}", "${unresolved}"):
                settings.write_text(f'<settings><servers><server><id>custom</id><username>publisher</username><password>{password}</password></server></servers></settings>', encoding="utf-8")
                with self.assertRaises(ValueError):
                    publication_credentials(settings, "custom")
            settings.write_text("<settings>malformed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "valid XML"):
                publication_credentials(settings, "custom")
            settings.unlink()
            with self.assertRaisesRegex(ValueError, "Cannot read Maven settings"):
                publication_credentials(settings, "custom")

    def test_upload_passes_credentials_in_environment_only(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            maven = home / ".m2"
            maven.mkdir()
            (maven / "settings.xml").write_text('<settings><servers><server><id>nexus-releases</id><username>home-user</username><password>home-password</password></server></servers></settings>', encoding="utf-8")
            arguments = ["publish", "--settings", str(home / "missing.xml"), "--repository-url", "http://dragon:8089/repository/pypi-hosted/"]
            environment = {"HOME": str(home), "USERPROFILE": str(home), "TWINE_USERNAME": "publisher", "TWINE_PASSWORD": "secret"}
            with patch.dict(os.environ, environment, clear=True), patch("sys.argv", arguments), patch("ci.publish_package.publication_files", return_value=[Path("package.whl"), Path("package.tar.gz")]), patch("ci.publish_package.subprocess.run") as run:
                publish_main()
                self.assertNotIn("secret", " ".join(run.call_args.args[0]))
                self.assertEqual(run.call_args.kwargs["env"]["TWINE_PASSWORD"], "secret")
                self.assertEqual(run.call_args.kwargs["env"]["TWINE_USERNAME"], "publisher")

    def test_upload_uses_default_maven_settings_from_isolated_home(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            maven = home / ".m2"
            maven.mkdir()
            (maven / "settings.xml").write_text('<settings><servers><server><id>nexus-releases</id><username>home-user</username><password>home-password</password></server></servers></settings>', encoding="utf-8")
            environment = {"HOME": str(home), "USERPROFILE": str(home), "TWINE_USERNAME": "other", "TWINE_PASSWORD": "other-password", "TWINE_REPOSITORY_URL": "http://dragon:8089/repository/pypi-hosted/"}
            with patch.dict(os.environ, environment, clear=True), patch("sys.argv", ["publish"]), patch("ci.publish_package.publication_files", return_value=[Path("package.whl"), Path("package.tar.gz")]), patch("ci.publish_package.subprocess.run") as run:
                publish_main()
                self.assertEqual(run.call_args.kwargs["env"]["TWINE_USERNAME"], "home-user")
                self.assertEqual(run.call_args.kwargs["env"]["TWINE_PASSWORD"], "home-password")

    def test_upload_uses_configured_maven_file_and_server(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "settings.xml"
            settings.write_text('<settings><servers><server><id>custom</id><username>maven-user</username><password>maven-password</password></server></servers></settings>', encoding="utf-8")
            environment = {"MAVEN_SETTINGS_PATH": str(settings), "MAVEN_SERVER_ID": "custom", "TWINE_REPOSITORY_URL": "http://dragon:8089/repository/pypi-hosted/"}
            with patch.dict(os.environ, environment, clear=True), patch("sys.argv", ["publish"]), patch("ci.publish_package.publication_files", return_value=[Path("package.whl"), Path("package.tar.gz")]), patch("ci.publish_package.subprocess.run") as run:
                publish_main()
                self.assertEqual(run.call_args.kwargs["env"]["TWINE_USERNAME"], "maven-user")
                self.assertEqual(run.call_args.kwargs["env"]["TWINE_PASSWORD"], "maven-password")
                self.assertNotIn("maven-password", " ".join(run.call_args.args[0]))
                self.assertNotIn("TWINE_PASSWORD", os.environ)

    def test_preflight_checks_credentials_without_artifacts_or_upload(self):
        with tempfile.TemporaryDirectory() as directory:
            arguments = ["publish", "--settings", str(Path(directory) / "missing.xml"), "--check-credentials", "--repository-url", "http://dragon:8089/repository/pypi-hosted/"]
            with patch.dict(os.environ, {"TWINE_USERNAME": "publisher", "TWINE_PASSWORD": "secret"}, clear=True), patch("sys.argv", arguments), patch("ci.publish_package.publication_files") as artifacts, patch("ci.publish_package.subprocess.run") as run, patch("builtins.print") as output:
                publish_main()
                artifacts.assert_not_called()
                run.assert_not_called()
                self.assertNotIn("secret", str(output.call_args))

    def test_release_and_development_versions(self):
        self.assertEqual(package_version("0.1.0", tag="v0.1.0"), "0.1.0")
        self.assertEqual(package_version("0.1.0", build_number="42"), "0.1.0.dev42")
        for values in ({"tag": "v0.2.0"}, {"build_number": ""}, {"build_number": "../1"}, {"build_number": "0"}):
            with self.assertRaises(ValueError):
                package_version("0.1.0", **values)
        with self.assertRaises(ValueError):
            package_version("0.1.0rc1", build_number="1")

    def test_only_project_version_is_replaced(self):
        original = '[project]\nversion = "0.1.0"\n[tool.example]\nversion = "unchanged"\n'
        self.assertEqual(versioned_project(original, "0.1.0.dev7"), original.replace('"0.1.0"', '"0.1.0.dev7"'))

    def test_staging_excludes_host_resources_and_leaves_source_version_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            root.mkdir()
            original = '[project]\nversion = "0.1.0"\n'
            (root / "pyproject.toml").write_text(original, encoding="utf-8")
            (root / "README.md").write_text("test", encoding="utf-8")
            package = root / "src" / "som_agentic_player"
            package.mkdir(parents=True)
            (package / "__init__.py").touch()
            (root / "resources").mkdir()
            (root / "resources" / "secret.yml").touch()
            staged = Path(directory) / "staged"
            with patch("ci.build_package.ROOT", root):
                stage_source(staged, "0.1.0.dev7")
            self.assertFalse((staged / "resources").exists())
            self.assertTrue((staged / "src" / "som_agentic_player" / "__init__.py").exists())
            self.assertEqual((root / "pyproject.toml").read_text(encoding="utf-8"), original)

    def test_manifest_checksums_and_verification_receipt_gate_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = [root / "package.whl", root / "package.tar.gz"]
            for file in files:
                file.write_bytes(b"artifact")
            manifest = root / "manifest.json"
            data = {"files": [{"name": file.name, "sha256": digest(file)} for file in files]}
            manifest.write_text(json.dumps(data), encoding="utf-8")
            receipt = root / "verified.json"
            self.assertEqual(read_artifacts(manifest)[1], files)
            with patch("ci.publish_package.read_artifacts", side_effect=lambda: read_artifacts(manifest)), patch("ci.publish_package.MANIFEST", manifest), patch("ci.publish_package.RECEIPT", receipt):
                with self.assertRaises(FileNotFoundError):
                    publication_files()
                receipt.write_text(json.dumps({"manifest_sha256": digest(manifest)}), encoding="utf-8")
                self.assertEqual(publication_files(), files)
                files[0].write_bytes(b"tampered")
                with self.assertRaises(ValueError):
                    publication_files()
            data["files"][0]["name"] = "../package.whl"
            manifest.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_artifacts(manifest)

    def test_credentials_cannot_be_embedded_in_upload_url(self):
        self.assertEqual(repository_url("http://dragon:8089/repository/pypi-hosted/"), "http://dragon:8089/repository/pypi-hosted/")
        for url in ("", "file:///tmp/artifacts", "https://user:password@dragon/repo", "https://dragon/repo?token=secret"):
            with self.assertRaises(ValueError):
                repository_url(url)
