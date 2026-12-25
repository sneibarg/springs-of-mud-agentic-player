from dataclasses import replace

from som_agentic_player.km.KmSyntax import frame
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.observe.TrainingReader import unique_service_being
from som_agentic_player.play.GameplayProposal import GameplayProposal


class TrainingGameplay:
    """Find the remembered practitioner and trainer, then spend one session at a time."""

    def __init__(self, memory, knowledge, learned):
        self.memory = memory
        self.knowledge = knowledge
        self.learned = learned

    def context(self) -> str:
        state = self.memory.session.training
        skills = ",".join(skill["name"] for skill in state.skills)
        return f"{state.revision}:{state.request_status}:{state.practices}:{state.trains}:{state.practitioner_room_id}:{state.trainer_room_id}:{state.practice_listed}:{','.join(state.train_stats)}:{skills}"

    def choose(self):
        session = self.memory.session
        state = session.training
        if state.request_status != "seeking":
            return None
        self._recover()
        if session.combat.fighting or not session.room.current or not session.room.presence_complete:
            return self._wait("Training waits for a complete current room outside combat.")
        self._capture()
        if not state.counts_known(session.progress.level) or session.progress.score_count == 0:
            return self._proposal("score") or self._wait("Score is unavailable.")
        here = session.room.room_id
        if state.practitioner_room_id == here and state.needs_practice():
            proposal = self._practice_here()
            if proposal is not None:
                return proposal
        if state.trainer_room_id == here and state.needs_train():
            proposal = self._train_here()
            if proposal is not None:
                return proposal
        if state.finished():
            return self._complete()
        if state.practitioner_room_id and state.needs_practice() and state.practitioner_room_id != here:
            return self._route(state.practitioner_room_id, "practitioner")
        if state.trainer_room_id and state.needs_train() and state.trainer_room_id != here:
            return self._route(state.trainer_room_id, "trainer")
        if state.finished():
            return self._complete()
        return self._probe()

    def _proposal(self, command: str):
        session = self.memory.session
        if not session.command_available(command.partition(" ")[0]) or session.training.tried(command, session.room):
            return None
        if session.training.reason:
            session.training.reason = ""
        return GameplayProposal(command, training_context=self.context())

    def _wait(self, reason: str):
        state = self.memory.session.training
        if state.reason != reason:
            state.reason = reason
            self.memory.checkpoint()
        return GameplayProposal()

    def _complete(self):
        state = self.memory.session.training
        state.request_status = "complete"
        state.reason = "Trains and practices for this level are spent."
        state.revision += 1
        self.memory.checkpoint()
        return None

    def _practice_here(self):
        state = self.memory.session.training
        if not state.practice_listed:
            proposal = self._proposal("practice")
            if proposal is not None:
                return proposal
            return self._wait("Practice is unavailable.") if not self.memory.session.command_available("practice") else None
        skill = state.next_skill()
        if not skill:
            self._block_practice()
            return None
        proposal = self._proposal("practice " + skill)
        if proposal is not None:
            return proposal
        return self._wait("Practice is unavailable.") if not self.memory.session.command_available("practice") else None

    def _train_here(self):
        state = self.memory.session.training
        if not state.train_listed:
            proposal = self._proposal("train")
            if proposal is not None:
                return proposal
            return self._wait("Train is unavailable.") if not self.memory.session.command_available("train") else None
        stat = state.next_stat()
        if not stat:
            if not state.train_exhausted:
                state.train_exhausted = True
                state.revision += 1
                self.memory.checkpoint()
            return None
        proposal = self._proposal("train " + stat)
        if proposal is not None:
            return proposal
        return self._wait("Train is unavailable.") if not self.memory.session.command_available("train") else None

    def _block_practice(self) -> None:
        state = self.memory.session.training
        if not state.practice_blocked:
            state.practice_blocked = True
            state.revision += 1
            self.memory.checkpoint()

    def _route(self, destination: str, role: str):
        routed = self.learned.route_to(destination)
        command = routed.command
        if command and not self.memory.session.training.tried(command, self.memory.session.room):
            if self.memory.session.training.reason:
                self.memory.session.training.reason = ""
            return replace(routed, training_context=self.context())
        return self._wait(f"No confirmed route to the {role}.")

    def _probe(self):
        session = self.memory.session
        state = session.training
        if unique_service_being(self.memory) is None:
            return None
        here = session.room.room_id
        if not state.trainer_room_id and not state.absent_for(here, "trainer") and state.needs_train():
            proposal = self._proposal("train")
            if proposal is not None:
                return proposal
            if not state.tried("train", session.room) and not session.command_available("train"):
                return None
        if state.practitioner_room_id or state.absent_for(here, "practitioner") or not state.needs_practice():
            return None
        if not state.practice_listed:
            return self._proposal("practice")
        skill = state.next_skill()
        if not skill:
            self._block_practice()
            return None
        return self._proposal("practice " + skill)

    def _capture(self) -> None:
        state = self.memory.session.training
        visit = self.memory.session.room
        for being in self.memory.current_beings():
            if being.room_id == visit.room_id and being.npc_type == "practitioner":
                state.remember("practitioner", visit.room_id, being.name)
            if being.room_id == visit.room_id and being.npc_type == "trainer":
                state.remember("trainer", visit.room_id, being.name)

    def _recover(self) -> None:
        state = self.memory.session.training
        for previous in reversed(self.memory.prior_sessions):
            self._copy_rooms(state, previous.training)
        for being in (*self.memory.npcs(), *self.memory.mobiles()):
            if being.npc_type == "practitioner" and being.room_id and not state.practitioner_room_id:
                state.remember("practitioner", being.room_id, being.name)
            if being.npc_type == "trainer" and being.room_id and not state.trainer_room_id:
                state.remember("trainer", being.room_id, being.name)
        situation = getattr(self.knowledge, "situation", None)
        if situation is None or (state.practitioner_room_id and state.trainer_room_id):
            return
        player = situation.player_name
        names = WorldFrameNames.from_memory(player, self.memory)
        rooms = {}
        for room in self.memory.rooms():
            rooms[names.room(room.room_id)] = room.room_id
            rooms[frame(player, "room", room.room_id)] = room.room_id
        for item in situation.frames:
            try:
                kind = item.scalar("som-npc-type")
                last = item.scalar("som-mobile-last-room")
            except ValueError:
                continue
            if kind is None or kind.kind != "symbol" or kind.value not in {"practitioner", "trainer"} or last is None or last.kind != "reference":
                continue
            room_id = rooms.get(last.value, "")
            if room_id:
                state.remember(kind.value, room_id, "")

    def _copy_rooms(self, state, older) -> None:
        if not state.practitioner_room_id and older.practitioner_room_id:
            state.remember("practitioner", older.practitioner_room_id, older.practitioner_name)
        if not state.trainer_room_id and older.trainer_room_id:
            state.remember("trainer", older.trainer_room_id, older.trainer_name)
