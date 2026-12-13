import json
import logging


logger = logging.getLogger(__name__)


class EvidenceReviewControl:
    """Review dispositions run through the same serialized control path as gameplay."""

    def __init__(self, memory):
        self.memory = memory

    def handle(self, argument: str) -> str:
        parts = argument.split()
        action = parts[0]
        selector = parts[1] if len(parts) > 1 else ""
        sessions = [*self.memory.prior_sessions, self.memory.session]
        entries = [(session, record) for session in sessions for record in session.evidence.records if record.observation_id in session.evidence.review.reasons]
        if action == "discard":
            selected = [(session, record) for session, record in entries if record.observation_id not in session.evidence.review.discarded_ids and (selector == "all" or record.observation_id == selector)]
            if not selected:
                return "No matching evidence in the review queue."
            for session, record in selected:
                session.evidence.review.discard([record.observation_id])
                session.bootstrap.update_handoff(session.evidence, session.handoff.blocked)
                logger.info("Operator discarded review evidence %s: kind=%s reason=%s. KM acceptance is unchanged.", record.observation_id, record.kind, session.evidence.review.reasons[record.observation_id])
            self.memory.checkpoint()
            return f"Discarded {len(selected)} review evidence records. KM acceptance is unchanged."
        if selector and not selector.isdecimal():
            found = next(((session, record) for session, record in entries if record.observation_id == selector), None)
            if found is None:
                return "No matching evidence in the review queue."
            session, record = found
            sources = self._sources(session, record)
            return json.dumps({**self._summary(session, record), "frame_lines": list(self._lines(session, record)), "evidence": self._detail(record), "sources": sources}, indent=2)
        offset = int(selector or 0)
        active = [(session, record) for session, record in entries if record.observation_id not in session.evidence.review.discarded_ids]
        page = active[offset:offset + 20]
        return json.dumps({"pending_review": len(active), "discarded": len(entries) - len(active), "offset": offset, "next_offset": offset + len(page) if offset + len(page) < len(active) else None, "items": [self._summary(session, record) for session, record in page]}, indent=2)

    def _summary(self, session, record) -> dict:
        journal = session.evidence
        return {"id": record.observation_id, "status": "discarded" if record.observation_id in journal.review.discarded_ids else "review", "kind": record.kind, "origin": record.origin, "command": record.command, "reason": journal.review.reasons[record.observation_id], "historical": session is not self.memory.session, "preview": [line[:200] for line in self._lines(session, record)[:3]]}

    def _lines(self, session, record):
        return record.lines or next((source.lines for source in reversed(session.evidence.records) if source.observation_id in record.source_ids), ())

    def _detail(self, record):
        detail = record.to_review()
        if record.kind == "model_enrichment" and record.command in {"look", "items", "exits", "mobs"}:
            # Older checkpoints duplicated the command/help catalog in every room
            # interpretation. Keep it in the journal, but keep room inspection focused.
            payload = dict(detail["payload"])
            commands = payload.pop("commands", None)
            if commands is not None:
                detail["omitted_payload_fields"] = {"commands": len(commands)}
            payload.setdefault("applied_fields", ["items"] if record.command == "look" and payload.get("applied") else [])
            detail["payload"] = payload
        return detail

    def _sources(self, session, record):
        records = {source.observation_id: source for source in session.evidence.records}
        identifiers = list(record.source_ids)
        seen = {record.observation_id}
        sources = []
        for identifier in identifiers:
            if identifier in seen or identifier not in records:
                continue
            seen.add(identifier)
            source = records[identifier]
            sources.append(self._detail(source))
            identifiers.extend(source.source_ids)
        return sources
