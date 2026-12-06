import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from packaging.version import Version

from ci.artifacts import MANIFEST, OUTPUT, ROOT, digest


def package_version(base: str, *, tag: str = "", build_number: str = "") -> str:
    version = Version(base)
    if version.is_prerelease or version.is_postrelease or version.local is not None:
        raise ValueError("The committed project version must be a final release version")
    if tag:
        if tag != f"v{version}":
            raise ValueError("Release tag must exactly match v<project.version> in pyproject.toml")
        return str(version)
    if not re.fullmatch(r"[1-9][0-9]*", build_number):
        raise ValueError("Development builds require a positive Jenkins BUILD_NUMBER")
    return f"{version}.dev{build_number}"


def versioned_project(text: str, version: str) -> str:
    lines = text.splitlines()
    in_project = False
    replaced = False
    for index, line in enumerate(lines):
        if line.startswith("["):
            in_project = line.strip() == "[project]"
        if in_project and re.match(r"version\s*=", line):
            lines[index] = f'version = "{Version(version)}"'
            replaced = True
    if not replaced:
        raise ValueError("pyproject.toml must declare a static project.version")
    return "\n".join(lines) + "\n"


def stage_source(destination: Path, version: str) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    (destination / "pyproject.toml").write_text(versioned_project(project, version), encoding="utf-8")
    shutil.copy2(ROOT / "README.md", destination / "README.md")
    if (ROOT / "LICENSE").is_file():
        shutil.copy2(ROOT / "LICENSE", destination / "LICENSE")
    shutil.copytree(ROOT / "src" / "som_agentic_player", destination / "src" / "som_agentic_player", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Build versioned distributions from an isolated source copy.")
    parser.add_argument("--tag", default=os.environ.get("TAG_NAME", ""))
    parser.add_argument("--build-number", default=os.environ.get("BUILD_NUMBER", ""))
    args = parser.parse_args()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = package_version(project["project"]["version"], tag=args.tag, build_number=args.build_number)
    allowed = (ROOT / "build" / "ci").resolve()
    target = OUTPUT.resolve()
    if not target.is_relative_to(allowed) or target == allowed or not target.is_relative_to(ROOT.resolve()):
        raise ValueError("CI artifact directory must stay inside this checkout's build/ci directory")
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="package-", dir=allowed) as directory:
        source = Path(directory) / "source"
        stage_source(source, version)
        subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--outdir", str(target), str(source)], check=True)
    files = sorted(path for path in target.iterdir() if path.name.endswith((".whl", ".tar.gz")))
    if len(files) != 2:
        raise ValueError("Package build did not produce exactly two distributions")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    manifest = {"name": project["project"]["name"], "version": version, "commit": commit, "tag": args.tag, "files": [{"name": path.name, "sha256": digest(path)} for path in files]}
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    subprocess.run([sys.executable, "-m", "twine", "check", "--strict", *map(str, files)], check=True)
    print(f"Built {manifest['name']} {version} from {commit}")


if __name__ == "__main__":
    main()
