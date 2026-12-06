from dataclasses import dataclass
from datetime import datetime, timezone

from som_agentic_player.memory.HandoffState import HandoffState
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge


@dataclass(frozen=True)
class RuntimeCheckpoint:
    version: int
    owner: dict
    saved_at: str
    memory: dict
    knowledge: dict | None

    @staticmethod
    def owner_for(agent) -> dict:
        return {"agent_id": agent.id, "agent_name": agent.name, "account_name": agent.account_name, "character_name": agent.character_name}

    @classmethod
    def capture(cls, agent, memory, knowledge=None) -> "RuntimeCheckpoint":
        document = knowledge.to_checkpoint() if knowledge is not None else None
        return cls(1, cls.owner_for(agent), datetime.now(timezone.utc).isoformat(), memory.to_review(), document)

    @classmethod
    def from_json(cls, data: dict) -> "RuntimeCheckpoint":
        if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1 or not isinstance(data.get("owner"), dict) or not isinstance(data.get("memory"), dict) or not isinstance(data.get("saved_at"), str) or data.get("knowledge") is not None and not isinstance(data["knowledge"], dict):
            raise ValueError("Unsupported or malformed runtime checkpoint")
        if set(data["owner"]) != {"agent_id", "agent_name", "account_name", "character_name"} or any(not isinstance(value, str) or not value for value in data["owner"].values()):
            raise ValueError("Runtime checkpoint owner is malformed")
        return cls(**data)

    def restore(self):
        memory = WorkingMemory.from_json(self.memory)
        sessions = memory.prior_sessions + [memory.session]
        streams = set()
        for session in sessions:
            identity = session.identity
            if identity is None and any(record.transferable for record in session.evidence.records):
                raise ValueError("Checkpoint evidence has no authenticated session identity")
            if identity is not None:
                if identity.agent_id != self.owner["agent_id"] or identity.agent_name != self.owner["agent_name"] or identity.account_name.casefold() != self.owner["account_name"].casefold() or identity.character_name.casefold() != self.owner["character_name"].casefold() or identity.session_id != session.evidence.stream_id:
                    raise ValueError("Checkpoint session belongs to another owner or stream")
            if session.evidence.stream_id and session.evidence.stream_id in streams:
                raise ValueError("Checkpoint contains duplicate journal streams")
            streams.add(session.evidence.stream_id)
            seen = set()
            for record in session.evidence.records:
                if any(identifier not in seen for identifier in record.source_ids):
                    raise ValueError("Checkpoint evidence source is missing or out of order")
                seen.add(record.observation_id)
            # A service restart cannot be detected through the current API. Reproject in order.
            session.evidence.accepted_ids.clear()
            session.handoff = HandoffState(player_name=identity.player_name if identity is not None else "")
            session.recovery_pending = identity is not None and any(record.transferable for record in session.evidence.records)
            session.room.current = False
            session.room.presence_complete = False
            session.room.occupant_ids.clear()
            session.room.fresh.clear()
            session.clear_command_availability()
            session.last_prompt = ""
            session.combat.leave_fight()
            session.combat.engaged.clear()
            session.inference.active_request = None
            session.inference.status = "stale"
            session.intent.gear_invalidated_at = len(session.evidence.records)
        # Preserve progress and interrupted actions historically; never resend them in a new login.
        memory.prior_sessions = [session for session in sessions if session.identity is not None or session.evidence.records]
        memory.session = PlaySession()
        knowledge = WorldKnowledge.from_checkpoint(self.knowledge) if self.knowledge is not None else None
        return memory, knowledge
