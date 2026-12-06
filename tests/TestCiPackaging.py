import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ci.artifacts import digest, read_artifacts
from ci.build_package import package_version, stage_source, versioned_project
from ci.publish_package import publication_files, repository_url


class TestCiPackaging(unittest.TestCase):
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
