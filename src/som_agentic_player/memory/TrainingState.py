from dataclasses import asdict, dataclass, field
import re

from som_agentic_player.util.SharedUtil import SharedUtil


_STATS = ("hp", "mana", "str", "int", "wis", "dex", "con")
_ROLES = {"practitioner", "trainer"}


@dataclass
class TrainingState:
    """Operator request to find the practitioner and trainer and spend this level's sessions."""

    request_status: str = "idle"
    practices: int | None = None
    trains: int | None = None
    counts_level: int | None = None
    skills: list = field(default_factory=list)
    train_stats: list = field(default_factory=list)
    skipped_skills: list = field(default_factory=list)
    skipped_stats: list = field(default_factory=list)
    practice_listed: bool = False
    train_listed: bool = False
    practice_exhausted: bool = False
    train_exhausted: bool = False
    practice_blocked: bool = False
    practitioner_room_id: str = ""
    trainer_room_id: str = ""
    practitioner_name: str = ""
    trainer_name: str = ""
    absent: dict = field(default_factory=dict)
    attempts: dict = field(default_factory=dict)
    reason: str = ""
    revision: int = 0

    def request(self, verb: str) -> None:
        if verb not in {"on", "off"}:
            raise ValueError("Training request must be on or off")
        self.reason = ""
        self.revision += 1
        if verb == "off":
            self.request_status = "idle"
            return
        self.request_status = "seeking"
        self.practice_exhausted = False
        self.train_exhausted = False
        self.practice_blocked = False
        self.practice_listed = False
        self.train_listed = False
        self.skills = []
        self.train_stats = []
        self.skipped_skills = []
        self.skipped_stats = []
        self.attempts = {}

    def note_counts(self, practices: int, trains: int, level: int) -> None:
        if type(practices) is not int or type(trains) is not int or type(level) is not int or practices < 0 or trains < 0 or level < 0:
            raise ValueError("Invalid training counts")
        changed = self.counts_level != level
        self.practices = practices
        self.trains = trains
        self.counts_level = level
        if practices == 0 or changed:
            self.practice_exhausted = practices == 0
        if trains == 0 or changed:
            self.train_exhausted = trains == 0
        if changed:
            self.practice_blocked = False
            self.practice_listed = False
            self.train_listed = False
            self.skills = []
            self.train_stats = []
            self.skipped_skills = []
            self.skipped_stats = []

    def invalidate_counts(self) -> None:
        self.practices = None
        self.trains = None
        self.counts_level = None
        self.practice_exhausted = False
        self.train_exhausted = False
        self.practice_blocked = False

    def counts_known(self, level: int) -> bool:
        return self.practices is not None and self.trains is not None and self.counts_level == level

    def needs_practice(self) -> bool:
        return self.practices is not None and self.practices > 0 and not self.practice_exhausted and not self.practice_blocked

    def needs_train(self) -> bool:
        return self.trains is not None and self.trains > 0 and not self.train_exhausted

    def finished(self) -> bool:
        """Nothing left to spend. Stored rooms stay in place for a later request."""
        return self.practices is not None and self.trains is not None and not self.needs_practice() and not self.needs_train()

    def remember(self, role: str, room_id: str, name: str) -> None:
        if role not in _ROLES or not room_id:
            return
        if role == "practitioner":
            self.practitioner_room_id = room_id
            self.practitioner_name = name
        else:
            self.trainer_room_id = room_id
            self.trainer_name = name

    def mark_absent(self, room_id: str, role: str) -> None:
        if not room_id or role not in _ROLES:
            return
        found = self.absent.setdefault(room_id, [])
        if role not in found:
            found.append(role)
        if role == "practitioner" and self.practitioner_room_id == room_id:
            self.practitioner_room_id = ""
            self.practitioner_name = ""
        if role == "trainer" and self.trainer_room_id == room_id:
            self.trainer_room_id = ""
            self.trainer_name = ""

    def absent_for(self, room_id: str, role: str) -> bool:
        return role in self.absent.get(room_id, [])

    def absorb(self, reply) -> None:
        if reply.practice_listed:
            self.practice_listed = True
            if reply.skills:
                self.skills = [{"name": name, "percent": percent} for name, percent in reply.skills]
        if reply.practices is not None:
            self.practices = reply.practices
            if reply.practices == 0:
                self.practice_exhausted = True
        if reply.train_listed:
            self.train_listed = True
            self.train_stats = list(reply.train_stats)
        if reply.trains is not None:
            self.trains = reply.trains
            if reply.trains == 0:
                self.train_exhausted = True
        if reply.practice_exhausted:
            self.practice_exhausted = True
            self.practices = 0
        if reply.train_exhausted and reply.trains == 0:
            self.train_exhausted = True
            self.trains = 0
        if reply.train_nothing_left:
            self.train_exhausted = True
        if reply.skipped_skill and reply.skipped_skill not in self.skipped_skills:
            self.skipped_skills.append(reply.skipped_skill)
        if reply.skipped_stat and reply.skipped_stat not in self.skipped_stats:
            self.skipped_stats.append(reply.skipped_stat)
        if reply.spent_practice and self.practices is not None and self.practices > 0:
            self.practices -= 1
            if self.practices == 0:
                self.practice_exhausted = True
            if reply.spent_practice not in self.skipped_skills and any(skill["name"] == reply.spent_practice and skill["percent"] >= 100 for skill in self.skills):
                self.skipped_skills.append(reply.spent_practice)
        if reply.spent_train and self.trains is not None and self.trains > 0:
            self.trains -= 1
            if self.trains == 0:
                self.train_exhausted = True

    def next_skill(self) -> str:
        skipped = {name.casefold() for name in self.skipped_skills}
        for skill in self.skills:
            name = skill.get("name", "")
            if skill.get("percent", 100) < 100 and name.casefold() not in skipped and re.fullmatch(r"[A-Za-z][A-Za-z '-]*", name):
                return name
        return ""

    def next_stat(self) -> str:
        skipped = set(self.skipped_stats)
        return next((stat for stat in self.train_stats if stat in _STATS and stat not in skipped), "")

    def attempt_key(self, room) -> str:
        return f"{self.revision}:{room.visit_id}"

    def tried(self, command: str, room) -> bool:
        return self.attempts.get(command) == self.attempt_key(room)

    def sent(self, command: str, room) -> None:
        self.attempts[command] = self.attempt_key(room)
        if len(self.attempts) > 128:
            del self.attempts[next(iter(self.attempts))]

    def to_review(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data) -> "TrainingState":
        payload = SharedUtil.snake_tree(data or {})
        state = cls(request_status=payload.get("request_status", "idle"), practices=payload.get("practices"), trains=payload.get("trains"), counts_level=payload.get("counts_level"), skills=list(payload.get("skills", [])), train_stats=list(payload.get("train_stats", [])), skipped_skills=list(payload.get("skipped_skills", [])), skipped_stats=list(payload.get("skipped_stats", [])), practice_listed=payload.get("practice_listed", False), train_listed=payload.get("train_listed", False), practice_exhausted=payload.get("practice_exhausted", False), train_exhausted=payload.get("train_exhausted", False), practice_blocked=payload.get("practice_blocked", False), practitioner_room_id=payload.get("practitioner_room_id", ""), trainer_room_id=payload.get("trainer_room_id", ""), practitioner_name=payload.get("practitioner_name", ""), trainer_name=payload.get("trainer_name", ""), absent={key: list(value) for key, value in payload.get("absent", {}).items()}, attempts=dict(payload.get("attempts", {})), reason=payload.get("reason", ""), revision=payload.get("revision", 0))
        if state.request_status not in {"idle", "seeking", "complete"} or type(state.revision) is not int or state.revision < 0:
            raise ValueError("Invalid training request")
        if any(value is not None and (type(value) is not int or value < 0) for value in (state.practices, state.trains, state.counts_level)):
            raise ValueError("Invalid training counts")
        if any(type(value) is not bool for value in (state.practice_listed, state.train_listed, state.practice_exhausted, state.train_exhausted, state.practice_blocked)):
            raise ValueError("Invalid training flags")
        if any(not isinstance(value, str) for value in (state.practitioner_room_id, state.trainer_room_id, state.practitioner_name, state.trainer_name, state.reason)):
            raise ValueError("Invalid training location")
        if any(not isinstance(skill, dict) or not isinstance(skill.get("name"), str) or not skill["name"] or type(skill.get("percent")) is not int or not 0 <= skill["percent"] <= 100 for skill in state.skills):
            raise ValueError("Invalid practice list")
        if any(stat not in _STATS for stat in state.train_stats) or any(not isinstance(name, str) or not name for name in state.skipped_skills) or any(stat not in _STATS for stat in state.skipped_stats):
            raise ValueError("Invalid training list")
        if any(not isinstance(room_id, str) or not isinstance(roles, list) or any(role not in _ROLES for role in roles) for room_id, roles in state.absent.items()):
            raise ValueError("Invalid training absence")
        if any(not isinstance(command, str) or not isinstance(key, str) for command, key in state.attempts.items()):
            raise ValueError("Invalid training attempts")
        return state
