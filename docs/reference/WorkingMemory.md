# Working Memory

WorkingMemory owns the live PlaySession and ID-addressable historical beings, rooms, exits, items, encounter considers, command descriptions, and conversations. Current presence comes from `current_beings()`, not accumulated history. Duplicate names remain distinct; explicit IDs are required when names are ambiguous.

PlaySession composes RoomVisit, CombatState, PlayClock, GameplayIntent, PendingAction, EvidenceJournal, bootstrap progress, session identity, inference metadata, handoff receipts, and independent KM export status. Engine recreation shares these objects. A new authenticated login archives the previous session and requires a fresh playing prompt and command list.

Complete room observations replace current membership, exits, auras, and item sightings. Missing/partial sections cannot prove emptiness. Absent encounters lose freshness and current presence; historical records remain. Door flags, aggression, and unknown fields remain nullable. Consider freshness belongs to a concrete encounter and visit. Model enrichment must match the captured room ID/revision. See [Feedback-driven Gameplay](FeedbackGameplay.md).

`observe_commands` replaces current availability. Command descriptions and help cannot grant permission. Conversations retain topic, participants, location, and interest. `to_review` returns diagnostic data, including live and historical state; the operator `memory` command displays that data without saving it. `from_json` reconstructs the full ID-preserving checkpoint representation, including immutable journal payloads and opaque identity keys.

All pre-KM JSON collection import/export, snapshot writers, the memory REST client, and the Memories fixture have been removed. No legacy memory migration is performed. The runtime begins empty or restores a validated KM-era runtime checkpoint. A restart preserves pending work historically while requiring fresh tactical observations; interrupted game commands are never automatically resent.

Supported journal evidence is transferred through EvidenceHandoff. Unsupported records remain pending. Assertion acceptance, a player KM export, and a local checkpoint write are independent outcomes. See [Evidence to KM](KmEvidence.md), [Inference Requests](InferenceRequests.md), and [Runtime Persistence](RuntimePersistence.md).

## Numbered room-item targeting

SessionItem stores an optional server `observation_index` independently of display/enrichment order. Complete room item observations assign these positions; model-only descriptions cannot create them. Enrichment retains the matched raw object's ID and position, and indistinguishable duplicate lines cannot be assigned new model-invented identities. Optional `selector_keywords` holds a complete known alias list; an absent list is not proof that an alias does not match. These fields round-trip in runtime checkpoints and retain unknown defaults for older records.

SessionRoom.item_selector(item_id, keyword) resolves a physical item ID to ROM-style `N.keyword`. It counts preceding visible keyword/prefix matches in observed order and refuses unknown counts, missing/duplicate identities, and invalid command tokens. The gameplay consumer additionally requires a complete current room and fresh source/gear evidence. Examples are `get 1.sword` and `get 2.sword`; the ordinal is transient and never replaces the stable item ID.

## Gear recovery completion

GameplayIntent.complete_gear_recovery clears only a fulfilled wanted-item objective, requiring all requested IDs in both observed ownership and equipment. KnowledgeGameplay validates a fresh KM completion against the latest confirmed server gear state and its invalidation/room/level boundaries before invoking that transition. The completion is checkpointed; a new inference request then resumes level play or a queued route. Other intent policies, refusal blocks, and invalidation markers remain unchanged. Model output and projected gear states cannot finish recovery.

## Prompt frames and asynchronous events

Gameplay evaluates the complete interval ending at each published playing prompt before choosing another action. Every incomplete fragment, including speech and experience text, remains in PlaySession.observation_lines with immutable raw-source IDs until that closing prompt. Fragments and references survive engine recreation and checkpoint reconstruction; restart recovery still archives interrupted actions instead of resending them. A timed-out action can finish on a later prompt in the same authenticated session without another send. Each drained frame retains its own prompt, including when several prompts arrive in one tick.

GameEventObservation classifies every complete-frame line with its original index and text. It recognizes server weather/daylight messages, arrivals/departures, quoted speech channels, common socials, combat damage, item exchanges, presence listings, and outcomes. Remaining text is explicitly unclassified, room output, or protected command output. Arbitrary emotes, socials, spell messages, and future server formats are retained even when their meaning cannot be established by these parsers. Help/login/catalog pages remain protected command output; examples cannot manufacture live events. Quoted speech is excluded from outcome and room parsers.

Known arrivals receive distinct encounter IDs, preserving player classification and duplicate names. Unknown arrivals and ambiguous departures invalidate presence and require a fresh look; a duplicate name never selects an arbitrary encounter. Floor-item exchanges invalidate transient numbered selectors and gear evidence. Third-party combat invalidates local assessments without claiming that this player is fighting; incoming damage identifies a threat conservatively. Presence changes before a later complete listing are superseded by it; changes after the listing invalidate it. Death feedback is applied after listings and combat events so an earlier fighting line cannot resurrect a dead actor. Any arrival, departure, third-party combat, or unclassified text in a reward frame prevents confident encounter-yield attribution.

The semantic record retains the ordered event list beside its raw server-response source. Unsupported event kinds produce explicit KM mapping gaps and remain unacknowledged. Retention and local evaluation do not claim semantic interpretation of every free-form line, or KM support for weather, conversations, socials, and exchanges. These mapping gaps remain separate from review item 3's prompt-frame fix.
