from dataclasses import dataclass, field

from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class SessionIdentity:
    agent_name: str
    agent_id: str
    account_id: str
    account_name: str
    character_id: str
    character_name: str
    player_name: str
    session_id: str
    world_key: str
    connection: object = field(default=None, repr=False, compare=False)
    authentication: object = field(default=None, repr=False, compare=False)

    def to_review(self) -> dict:
        return {name: getattr(self, name) for name in ("agent_name", "agent_id", "account_id", "account_name", "character_id", "character_name", "player_name", "session_id", "world_key")}

    @classmethod
    def from_json(cls, data: dict) -> "SessionIdentity":
        payload = SharedUtil.snake_tree(data)
        return cls(**{name: payload[name] for name in ("agent_name", "agent_id", "account_id", "account_name", "character_id", "character_name", "player_name", "session_id", "world_key")})
