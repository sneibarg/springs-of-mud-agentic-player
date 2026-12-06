import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "build" / "ci" / "artifacts"
MANIFEST = OUTPUT / "manifest.json"
RECEIPT = OUTPUT / "verified.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_artifacts(manifest_path: Path = MANIFEST) -> tuple[dict, list[Path]]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("files", [])
    if len(entries) != 2:
        raise ValueError("Expected exactly one wheel and one source archive")
    files = []
    for entry in entries:
        name = entry["name"]
        if not isinstance(name, str) or Path(name).name != name or "/" in name or "\\" in name:
            raise ValueError("Artifact names must be plain filenames")
        path = manifest_path.parent / name
        if path.is_symlink() or not path.is_file() or digest(path) != entry["sha256"]:
            raise ValueError("Artifact is missing or its checksum changed")
        files.append(path)
    if sum(path.name.endswith(".whl") for path in files) != 1 or sum(path.name.endswith(".tar.gz") for path in files) != 1:
        raise ValueError("Expected exactly one wheel and one source archive")
    return manifest, files
