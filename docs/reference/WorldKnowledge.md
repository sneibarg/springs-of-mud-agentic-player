# World Knowledge

`WorldKnowledge` keeps local descriptions, an immutable snapshot of the player's retained KM situation, and cached typed conclusions for the bound session. Live presence, command availability, and confirmed possessions belong to the observation and memory paths. See [Working Memory](WorkingMemory.md) and [Typed World Knowledge View](KnowledgeView.md).

## Loading the retained situation

The configured agent's `logon` operation loads its KM situation before returning, so `wk` works while idle. The read leaves the login prompt pending and does not start gameplay. An attached HostSession loads during initial bootstrap, play, or explicit bootstrap when the runtime takes control. The load is reused for the same session, authentication object, and KM player. A new login or host lease can require a new read.

The runtime queries the authenticated player's scoped KM route with `(write-kb :situations (quote (*Player-...)) :reset-kb nil :include-explanationsp nil)`. It checks the success answer and reads the document from `text`. The bounded document reader accepts comments and quoted forms as data. Only the requested situation's assertion wrappers are mapped. Foreign wrappers, malformed or conflicting slots, incomplete responses, and projection errors prevent installation. A failed logon read returns retryable `knowledge_load_failed` and leaves the connection idle without the prior snapshot. See [Authentication](Authentication.md).

The read precedes bootstrap commands and recovery publication. With a symbolic `som-bootstrap (t)` and loaded command descriptions, initialization can reuse those descriptions after verifying the current prompt and server command list. An absent or false marker requires full bootstrap. Explicit bootstrap forces its requested scope. See [Bootstrap](Bootstrap.md).

## Assertions, descriptions, and queries

`PlayerSituation` groups typed assertions by frame. `situation_frames` provides read-only lookup, and `assertions` returns a flattened tuple. Values preserve reference, symbol, quoted text, integer, rational, nil, empty list, and nested list distinctions. Own and member properties and definitions keep their facets. Unknown slots and inert rule expressions remain browsable.

Applying a situation replaces local command, help, and indexed area descriptions. Indexed commands come first, followed by descriptions found on other command frames. Other asserted data stays in the snapshot. Game observations can update local descriptions separately from it. The operator's `wk` reads that snapshot with paged navigation and reference following. It issues no new KM request. See [Operator Control](OperatorControl.md#world-knowledge-navigation).

Bound typed queries cover commands, areas, routes, aggression, remembered mobile locations, gear recovery, and provision supplies. They evaluate selected slots and retain request provenance. Their results can inform one action after freshness and local evidence checks. The browsable assertion snapshot can differ from newer query results and observations. See [Inference Requests](InferenceRequests.md) and [Feedback-driven Gameplay](FeedbackGameplay.md).

## World facts and names

Area, room, exit, mobile, NPC, and reading frames use readable player-scoped names with deterministic identity suffixes. Area identity comes from the player and normalized area name. Catalog updates replace author and numeric bounds, clearing absent metadata with `nil`. Area listing alone supplies no explored-room link.

Room and encounter IDs distinguish duplicate names. Projection keeps the first captured labels, and exit and reading names also include observation or request identity. Query and gear references resolve those names through `WorldFrameNames`. Previously stored encoded references can still be resolved where gameplay recognizes legacy identities.

`som-known-npc` indexes nonplayer sightings and their consider and service classifications. Mota protection leaves service type unknown until supported by a bound reply. A confirmed healer can retain the original room refusal while leaving the tactical mobile indexes. Confirmed practitioners and trainers can carry a last-room link when the room has been explored. Training keeps the two service locations separately even when one NPC frame holds only its latest confirmed type.

A bound room refusal can publish `som-safe-room (t)` on the explored room. Area-scoped safe-room inference requires an independent `som-room-in-area` link. See [KM Evidence](KmEvidence.md).

## Persistence

`to_checkpoint()` stores local descriptions. `from_checkpoint()` restores them, and `apply_checkpoint()` replaces the local descriptions and clears the loaded situation. Live credentials and binding, the retained assertion snapshot, typed conclusions, and caches are excluded. `to_review()` includes the snapshot. A new login reads the live retained situation independently of any prior export. See [Runtime Persistence](RuntimePersistence.md).
