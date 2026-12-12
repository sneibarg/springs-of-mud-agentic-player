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
            sources = [source.to_review() for source in session.evidence.records if source.observation_id in record.source_ids]
            return json.dumps({**self._summary(session, record), "frame_lines": list(self._lines(session, record)), "evidence": record.to_review(), "sources": sources}, indent=2)
        offset = int(selector or 0)
        active = [(session, record) for session, record in entries if record.observation_id not in session.evidence.review.discarded_ids]
        page = active[offset:offset + 20]
        return json.dumps({"pending_review": len(active), "discarded": len(entries) - len(active), "offset": offset, "next_offset": offset + len(page) if offset + len(page) < len(active) else None, "items": [self._summary(session, record) for session, record in page]}, indent=2)

    def _summary(self, session, record) -> dict:
        journal = session.evidence
        return {"id": record.observation_id, "status": "discarded" if record.observation_id in journal.review.discarded_ids else "review", "kind": record.kind, "origin": record.origin, "command": record.command, "reason": journal.review.reasons[record.observation_id], "historical": session is not self.memory.session, "preview": [line[:200] for line in self._lines(session, record)[:3]]}

    def _lines(self, session, record):
        return record.lines or next((source.lines for source in reversed(session.evidence.records) if source.observation_id in record.source_ids), ())
