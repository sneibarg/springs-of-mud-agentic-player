import json

from pathlib import Path
from typing import List, Union

from som_agentic_player.agent.Agent import Agent


class AgentCollection:
    """Snapshot of the SOMDB.Agents collection."""

    DATABASE = "SOMDB"
    NAME = "Agents"
    FILENAME = "SOMDB.Agents.json"

    def __init__(self, agents: List[Agent], source: str):
        self.agents = agents
        self.source = source

    @classmethod
    def from_documents(cls, documents, source: str) -> "AgentCollection":
        if not isinstance(documents, list):
            raise ValueError(f"{source} must be a JSON array of agent documents")
        return cls([Agent.from_json(item) for item in documents], source)

    @classmethod
    def load(cls, path: Union[str, Path]) -> "AgentCollection":
        collection_path = Path(path)
        with collection_path.open(encoding="utf-8") as handle:
            payload = json.load(handle)
        return cls.from_documents(payload, str(collection_path))
