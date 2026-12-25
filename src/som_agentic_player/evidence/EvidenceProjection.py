import hashlib
import json
from dataclasses import asdict

from som_agentic_player.memory.CommandList import CommandList


class EvidenceProjection:
    """Disposable prefix cursor; no remote receipts or serialized authority."""

    def __init__(self, journal, history, map_record):
        self.journal = journal
        self.streams = tuple(history) + (journal,)
        self.stream_ids = tuple(stream.stream_id for stream in self.streams)
        self.lengths = tuple(len(stream.records) for stream in self.streams)
        self.prefixes = [[] for stream in self.streams]
        self.stream_index = 0
        self.prior = {}
        self.state = {"commands": CommandList(), "available": None, "command_rows": {}, "command_index": None, "areas": {}, "rooms": {}, "mobiles": {}, "sources": {}, "room_names": {}, "mobile_names": {}, "npcs": {}, "provisions": {}, "provision_managed": {}, "provision_raw": {}}
        self.map_record = map_record
        self.last_plan = None
        self.fingerprint = ""

    def valid_for(self, journal, history) -> bool:
        streams = tuple(history) + (journal,)
        if len(streams) != len(self.streams) or any(current is not previous for current, previous in zip(streams, self.streams)):
            return False
        for index, stream in enumerate(streams):
            prefix = self.prefixes[index]
            if stream.stream_id != self.stream_ids[index] or len(stream.records) < len(prefix):
                return False
            if index < len(streams) - 1 and len(stream.records) != self.lengths[index]:
                return False
            if any(stream.records[offset] is not record for offset, record in enumerate(prefix)):
                return False
        return True

    def plan(self, through: int, *, proceed):
        """Yield between records, retaining only the latest plan and folded indexes."""
        while self.stream_index < len(self.streams):
            stream = self.streams[self.stream_index]
            prefix = self.prefixes[self.stream_index]
            limit = through if stream is self.journal and self.stream_index == len(self.streams) - 1 else self.lengths[self.stream_index]
            while len(prefix) < limit:
                if not proceed():
                    return None
                item = stream.records[len(prefix)]
                if item.observation_id != f"{stream.stream_id}:{item.sequence}" or item.sequence != len(prefix) + 1 or any(identifier not in self.prior for identifier in item.source_ids):
                    raise ValueError("Invalid evidence prefix or source reference")
                if item.kind == "model_enrichment" and item.transferable:
                    expected = "help_index" if item.command == "categories" else "commands" if item.command == "commands" else "help" if item.command.startswith("help ") else "room"
                    if item.source != "model" or not item.source_ids or any(self.prior[identifier].source != "server" or self.prior[identifier].kind != expected for identifier in item.source_ids):
                        raise ValueError("Model enrichment requires its matching server observation")
                result = self.map_record(item, self.state)
                self.fingerprint = hashlib.sha256(json.dumps([self.fingerprint, asdict(item)], sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
                prefix.append(item)
                self.prior[item.observation_id] = item
                self.last_plan = result
            if self.stream_index == len(self.streams) - 1:
                return self.last_plan
            self.stream_index += 1
            self.prior = {}
            # Recovery clears historical availability between journals. Publish
            # this stream's command snapshots/index independently of that cache.
            self.state["available"] = None
            self.state["command_rows"] = {}
            self.state["command_index"] = None
