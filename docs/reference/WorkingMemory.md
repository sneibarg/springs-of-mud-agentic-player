# Working Memory

`WorkingMemory` owns the active `PlaySession` and ID-addressable records for rooms, exits, items, beings, and considers. It also holds learned command descriptions and conversations. The operator's `memory` command returns a diagnostic view of live and historical state. The engine can be recreated on the same session without losing that state. See [Operator Control](OperatorControl.md).

| Session state | Purpose |
| --- | --- |
| Room visit, combat, and progress | Presence and freshness, movement, threats, score clock, and unread-reply markers. |
| Commands, intent, and exploration | Server-observed availability, objectives, refusal blocks, and exploration progress. An observed empty command list differs from unknown availability. Help and cached descriptions supply metadata only. |
| Provisions, training, and wealth | Carried stock and needs, practice/train counts and known service rooms, and observed cash, owned assets, and buyer quotes. |
| Pending action, prompt, and fragments | In-flight command and source-linked input awaiting completion. |
| Identity, bootstrap, inference, and receipts | Active session binding, bootstrap stages, request metadata, evidence handoff, and independent KM export status. |

See [Play](Play.md), [Provisions](Provisions.md), and [Wealth](Wealth.md).

## Room and encounter identity

A complete look replaces current occupants, exits, auras, and item sightings. Partial room text can retain descriptions while leaving presence incomplete. `current_beings()` reads the current visit's occupant IDs. A new visit can have the same display name as an older room. Names never merge distinct visits or resolve an ambiguous command target. A confirmed direction can link the observed origin and destination without inventing a reverse edge. Door requirements and aggression retain explicit unknown states.

Consider freshness follows the encounter ID and visit. A protected reason survives a trailing generic refusal. A room or position refusal does not replace an established attackability assessment. A complete, bound `Not in this room.` verdict records `safe_room=true` on the current room. Later looks of that room preserve the flag.

Bound `heal`, `practice`, and `train` replies can establish healer, practitioner, or trainer service types when the corresponding reader can bind one eligible visible nonplayer. Confirmed service records preserve the consider reason, exclude the encounter from attack targets, and can update WorldKnowledge's descriptive classification. Training also stores the confirmed service room. See [Bootstrap](Bootstrap.md) and [KM Evidence](KmEvidence.md).

## Numbered room-item targeting

Complete server room observations assign an `observation_index` to raw objects in visible order. Enrichment must match the current room ID and revision. It preserves a uniquely matched object's ID and position, retains duplicate raw objects, and gives model-only descriptions no server position.

`SessionRoom.item_selector(item_id, keyword)` derives a selector such as `2.sword` from the item's ID and preceding prefix matches. Missing aliases, ambiguous identity, gaps in observed positions, or an invalid keyword can prevent selection. Floor-item exchanges invalidate positions when object order may have changed. A gear-recovery pickup also requires fresh confirmed gear state and a source assessment. Gear recovery clears the wanted list only after fresh KM completion agrees with observed ownership and equipment. See [Feedback-driven Gameplay](FeedbackGameplay.md).

## Prompt frames and asynchronous events

Gameplay buffers unfinished fragments with raw source IDs in `PlaySession`. At each closing prompt, the observation pipeline retains the original lines, overlapping regex matches, and ordered events. Protected help, login, and catalog pages keep their own interpretation. Quoted speech stays outside room and outcome parsing. Prompt-only and recognized background-only intervals can remain local provenance without semantic handoff work. See [Output Patterns](OutputPatterns.md).

Known arrivals can get distinct encounter IDs. Presence changes invalidate freshness, and ambiguous departures leave identity unresolved until refreshed. A later room snapshot supersedes earlier presence or item effects in the frame. Outcome processing uses filtered events and does not attribute experience to an encounter when combat, movement events, or other ambiguity invalidate the association. A pending command can finish on a later prompt in the same session without another send.

## Journal and recovery

The immutable journal links raw replies, semantic observations, and model enrichment. Handoff acknowledges fully accepted records. Unsupported or partial plans enter review before any new assertions from those plans are sent. Review and discard dispositions stay outside automatic transfer and preserve source history. Required bootstrap evidence still needs KM acceptance. See [Evidence Handoff](EvidenceHandoff.md).

Runtime checkpoints preserve IDs, pending actions, review dispositions, and historical state. `WorkingMemory.from_json()` reconstructs that data, while checkpoint restore archives prior sessions and starts a fresh tactical session. A new binding requires a current playing prompt and command verification before play. Recovery replays eligible evidence under matching identity and deployment, without resending interrupted commands. Local checkpoint writes, KM acceptance, and player export retain separate outcomes. See [Runtime Persistence](RuntimePersistence.md).
