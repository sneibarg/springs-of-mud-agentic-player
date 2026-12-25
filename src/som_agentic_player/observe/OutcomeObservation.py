from som_agentic_player.text.OutputPatterns import match_output

_GEAR = {"buy", "get", "wear", "wield", "hold", "remove", "drop", "give", "sell", "sacrifice", "donate", "put"}


class OutcomeObservation:
    """Conservative server feedback, applied before another decision can run."""

    def __init__(self, memory):
        self.memory = memory

    def receive(self, lines, command, raw, *, ambiguous: bool = False, state_lines=None):
        session = self.memory.session
        journal = session.evidence
        pending = session.pending_action
        room_id = pending.room_id if pending is not None and pending.room_id else session.room.movement_origin_id or session.room.room_id
        verb = command.partition(" ")[0].lower()
        text = "\n".join(lines)
        refusal_text = lines[0] if lines and any(match_output("exit_header", line.strip()) is not None for line in lines) else text
        refused = match_output("refusal", refusal_text) is not None
        if refused and command:
            session.intent.block(room_id, command)
        deaths = [match["name"] for line in lines if (match := match_output('death', line.strip())) is not None]
        current_deaths = deaths if state_lines is None else [match["name"] for line in state_lines if (match := match_output('death', line.strip())) is not None]
        gains = [int(match["amount"]) for line in lines if (match := match_output('experience', line.strip())) is not None]
        beings = self.memory.current_beings()
        witnessed = self.memory.room_by_id(room_id) if room_id else None
        if witnessed is not None and any(being.kind in {"mobile", "npc"} and any(being.name.casefold() == name.casefold() for name in current_deaths) for being in beings):
            witnessed.note_kill()
        candidates = set(session.combat.engaged)
        if pending is not None and verb == "kill" and pending.target_id:
            candidates.add(pending.target_id)
        targets = [being for being in beings if being.being_id in candidates and being.kind in {"mobile", "npc"} and len(deaths) == 1 and being.name.casefold() == deaths[0].casefold()]
        unambiguous = session.progress.level > 0 and len(deaths) == 1 and sum(being.name.casefold() == deaths[0].casefold() for being in beings) == 1 and len(candidates) == 1 and len(targets) == 1 and len(gains) == 1 and session.room.current and session.room.presence_complete and not session.combat.has_uninvited_threat() and not any(being.kind == "player" for being in beings) and match_output("shared_reward", text) is None
        for gain in gains:
            target = targets[0] if unambiguous and not ambiguous else None
            payload = {"amount": gain, "level": session.progress.level, "encounter_id": target.being_id if target is not None else None, "room_id": room_id}
            journal.append("experience", origin=raw.origin, command=command, source_ids=(raw.observation_id,), payload=payload, transferable=target is not None and session.progress.level > 0)
        # Explicit death/absence replaces presence, never all historical sightings with this name.
        absent = pending.target_id if pending is not None and verb in {"kill", "consider"} and any(line.strip().lower() == "they're not here." for line in lines) else ""
        removed = {being.being_id for being in beings if len([other for other in beings if other.name.casefold() == being.name.casefold()]) == 1 and any(being.name.casefold() == name.casefold() for name in current_deaths)}
        if absent:
            removed.add(absent)
        if removed:
            session.room.occupant_ids = [identifier for identifier in session.room.occupant_ids if identifier not in removed]
            session.room.fresh.difference_update(removed)
            session.room.revision += 1
            session.combat.retain_present(set(session.room.occupant_ids))
            if not session.combat.engaged and not session.combat.has_uninvited_threat():
                session.combat.leave_fight()
        if verb in _GEAR | {"inventory", "equipment", "look"} or any(match_output("exit_header", line.strip()) is not None for line in lines) or deaths or match_output("gear_change", text) is not None:
            session.intent.gear_invalidated_at = len(journal.records)
        if command and (refused or verb in _GEAR or removed):
            journal.append("action_feedback", origin=raw.origin, command=command, source_ids=(raw.observation_id,), payload={"room_id": room_id, "refused": refused, "removed": sorted(removed), "gear_invalidated": session.intent.gear_invalidated_at}, transferable=False)
