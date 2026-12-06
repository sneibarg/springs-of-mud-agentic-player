import hashlib
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path

from som_agentic_player.session.RuntimeCheckpoint import RuntimeCheckpoint


class CheckpointStore:
    """Versioned local state with atomic replacement; failed reads never become empty state."""

    def __init__(self, directory):
        self.directory = Path(directory)

    def path_for(self, agent):
        owner = json.dumps(RuntimeCheckpoint.owner_for(agent), sort_keys=True).encode("utf-8")
        return self.directory / (hashlib.sha256(owner).hexdigest() + ".json")

    def save(self, agent, memory, knowledge=None):
        checkpoint = RuntimeCheckpoint.capture(agent, memory, knowledge)
        payload = asdict(checkpoint)
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
        envelope = {"sha256": hashlib.sha256(encoded).hexdigest(), "checkpoint": payload}
        destination = self.path_for(agent)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=destination.parent, prefix=".checkpoint-", suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(envelope, handle, ensure_ascii=False, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return destination

    def load(self, agent):
        destination = self.path_for(agent)
        if not destination.exists():
            return None
        with destination.open(encoding="utf-8") as handle:
            envelope = json.load(handle)
        if not isinstance(envelope, dict) or not isinstance(envelope.get("checkpoint"), dict):
            raise ValueError("Runtime checkpoint envelope is malformed")
        payload = envelope["checkpoint"]
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if envelope.get("sha256") != hashlib.sha256(encoded).hexdigest():
            raise ValueError("Runtime checkpoint checksum does not match")
        checkpoint = RuntimeCheckpoint.from_json(payload)
        if checkpoint.owner != RuntimeCheckpoint.owner_for(agent):
            raise ValueError("Runtime checkpoint belongs to another agent")
        return checkpoint
