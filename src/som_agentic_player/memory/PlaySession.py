from dataclasses import asdict, dataclass, field

from som_agentic_player.memory.ExploreState import ExploreState
from som_agentic_player.memory.InferenceState import InferenceState
from som_agentic_player.memory.GameplayIntent import GameplayIntent
from som_agentic_player.memory.KmSaveState import KmSaveState
from som_agentic_player.memory.HandoffState import HandoffState
from som_agentic_player.memory.SessionIdentity import SessionIdentity
from som_agentic_player.memory.BootstrapProgress import BootstrapProgress
from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from som_agentic_player.memory.CombatState import CombatState
from som_agentic_player.memory.CommandList import CommandList
from som_agentic_player.memory.KnownCommand import KnownCommand
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.PlayClock import PlayClock
from som_agentic_player.memory.ProvisionState import ProvisionState
from som_agentic_player.memory.TrainingState import TrainingState
from som_agentic_player.memory.WealthState import WealthState
from som_agentic_player.memory.RoomVisit import RoomVisit
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class PlaySession:
    """Live process state owned by WorkingMemory, independent of the engine."""

    inference: InferenceState = field(default_factory=InferenceState)
    provisions: ProvisionState = field(default_factory=ProvisionState)
    training: TrainingState = field(default_factory=TrainingState)
    wealth: WealthState = field(default_factory=WealthState)
    intent: GameplayIntent = field(default_factory=GameplayIntent)
    explore: ExploreState = field(default_factory=ExploreState)
    km_save: KmSaveState = field(default_factory=KmSaveState)
    recovery_pending: bool = False
    identity: SessionIdentity | None = None
    handoff: HandoffState = field(default_factory=HandoffState)
    progress: PlayClock = field(default_factory=PlayClock)
    room: RoomVisit = field(default_factory=RoomVisit)
    combat: CombatState = field(default_factory=CombatState)
    pending_action: PendingAction | None = None
    last_prompt: str = ""
    look_unread: bool = False
    score_unread: bool = False
    areas_unread: bool = False
    observation_lines: list[str] = field(default_factory=list)
    observation_source_ids: list[str] = field(default_factory=list)
    available_commands: CommandList = field(default_factory=CommandList)
    commands_observed: bool = False
    evidence: EvidenceJournal = field(default_factory=EvidenceJournal)
    bootstrap: BootstrapProgress = field(default_factory=BootstrapProgress)

    def observe_commands(self, names: list[str]) -> None:
        self.available_commands.replace(KnownCommand(name) for name in names)
        self.commands_observed = True

    def clear_command_availability(self) -> None:
        self.available_commands = CommandList()
        self.commands_observed = False

    def command_available(self, name: str) -> bool:
        return self.commands_observed and self.available_commands.named(name) is not None

    def note_score(self, level: int, hours: int, exp_to_level: int, hit: int | None, max_hit: int | None, position: str) -> None:
        self.progress.note_score(level, hours, exp_to_level)
        self.combat.note_score(hit, max_hit, position)

    def to_review(self) -> dict:
        return {"wealth": self.wealth.to_review(), "provisions": self.provisions.to_review(), "training": self.training.to_review(), "km_save": self.km_save.to_review(), "recovery_pending": self.recovery_pending, "intent": self.intent.to_review(), "explore": self.explore.to_review(), "inference": self.inference.to_review(), "identity": self.identity.to_review() if self.identity is not None else None, "handoff": self.handoff.to_review(), "evidence": self.evidence.to_review(), "bootstrap": self.bootstrap.to_review(), "progress": asdict(self.progress), "room": self.room.to_review(), "combat": self.combat.to_review(), "pending_action": asdict(self.pending_action) if self.pending_action is not None else None, "last_prompt": self.last_prompt, "look_unread": self.look_unread, "score_unread": self.score_unread, "areas_unread": self.areas_unread, "observation_lines": list(self.observation_lines), "observation_source_ids": list(self.observation_source_ids), "available_commands": [command.name for command in self.available_commands.records()], "commands_observed": self.commands_observed}

    @classmethod
    def from_json(cls, data: dict) -> "PlaySession":
        payload = SharedUtil.camel_to_snake_case(data)
        pending = payload.get("pending_action")
        if not isinstance(payload.get("commands_observed", False), bool):
            raise ValueError("commands_observed must be a boolean")
        available = CommandList.from_json([{"name": name} for name in payload.get("available_commands", [])])
        return cls(wealth=WealthState.from_json(payload.get("wealth", {})), provisions=ProvisionState.from_json(payload.get("provisions", {})), training=TrainingState.from_json(payload.get("training", {})), km_save=KmSaveState.from_json(payload.get("km_save", {})), recovery_pending=payload.get("recovery_pending", False), intent=GameplayIntent.from_json(payload.get("intent", {})), explore=ExploreState.from_json(payload.get("explore", {})), inference=InferenceState.from_json(payload.get("inference", {})), identity=SessionIdentity.from_json(payload["identity"]) if payload.get("identity") is not None else None, handoff=HandoffState.from_json(payload.get("handoff", {})), evidence=EvidenceJournal.from_json(payload.get("evidence", {})), bootstrap=BootstrapProgress.from_json(payload.get("bootstrap", {})), progress=PlayClock.from_json(payload.get("progress", {})), room=RoomVisit.from_json(payload.get("room", {})), combat=CombatState.from_json(payload.get("combat", {})), pending_action=PendingAction.from_json(pending) if pending is not None else None, last_prompt=payload.get("last_prompt", ""), look_unread=payload.get("look_unread", False), score_unread=payload.get("score_unread", False), areas_unread=payload.get("areas_unread", False), observation_lines=list(payload.get("observation_lines", [])), observation_source_ids=list(payload.get("observation_source_ids", [])), available_commands=available, commands_observed=payload.get("commands_observed", False))
