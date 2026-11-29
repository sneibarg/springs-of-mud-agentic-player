# Runtime checkpoints and KM export

The runtime keeps three independent outcomes: journal evidence accepted by KM, a player situation exported by som-nlp-service, and a local runtime checkpoint written successfully. Saving one does not complete either of the others. The pre-KM memory/knowledge REST clients and JSON persistence have been removed; they are not compatibility inputs.

## Player export

`KmClient.save_player(player, timeout_s=...)` posts an empty JSON object to `/km/players/{player}/save`, respecting a configured `players_path`. `KmPlayer.save` delegates to it; `SessionBinding.save` checks authenticated identity and connection before and after the call. A successful response must explicitly contain `ok: true`, the exact starred player name, and a nonempty server-side `file` string. The path is an opaque receipt, never a local filesystem target. Missing players, transport/HTTP failures, malformed success bodies, and mismatched players cannot confirm a save.

`KmPersistence` exports on idle/shutdown and periodically when accepted evidence or partial expression receipts changed. Periodic cadence is 30 seconds, requests have a one-second timeout, and failures back off for five seconds. Idle/shutdown can also export newly derived knowledge even when assertion receipts did not change. Each export records `session.km_save`: status, error, last successful UTC timestamp/file, a receipt digest, accepted IDs, and the live journal's contiguous accepted coverage. Receipt membership is captured before the request; later acceptance is not credited to that export. Partial/unsupported evidence can coexist with an exported resource and remains pending. Export failure leaves assertion receipts and the previous successful export metadata intact.

## Local checkpoint

`CheckpointStore` writes version 1 runtime-owned JSON to `state/checkpoints/` by default. `runtime.checkpoint_directory` in agent.yml can set another operational storage directory; relative paths resolve against the configuration's repository root. The default directory is ignored by Git. The filename hashes the configured agent ID/name/account/character, avoiding name collisions and path interpolation.

The envelope contains an owner, UTC write time, full ID-preserving WorkingMemory review, optional local WorldKnowledge snapshot, and a SHA-256 checksum. It preserves session identities without live connection/auth objects, progress, intent, interrupted actions, journals/source links, pending evidence, handoff receipts, export metadata, explored rooms/exits/items, encounter considers, and prior-session archives. Inference metadata can remain historical; typed query caches/conclusions are excluded. Credentials, account objects, saved connections, and HTTP headers are not serialized.

Writes use a temporary file in the same directory, flush/fsync it, then atomically replace the previous checkpoint. Failed replacement leaves the old checkpoint intact and removes the temporary file. A checksum, schema version, owner, stream/order/source, duplicate identity, or domain reconstruction failure stops startup; it does not silently replace the file with an empty snapshot. The runtime starts empty or from this versioned KM-era checkpoint. Its local description snapshot can skip repeated help collection, while command availability is verified again from the game. No legacy snapshot fallback is performed.

`RuntimePersistence` attaches to the drive-thread memory. Shared observations and model enrichment checkpoint their source/semantic records, gameplay checkpoints its pending action before sending and its folded outcome afterward, and session activation checkpoints the identity. Periodic/idle/shutdown maintenance checkpoints receipts/export changes too. Pre-activation login text does not replace a valid checkpoint with an unauthenticated journal. A failed checkpoint stops further gameplay through PlayError; shutdown still closes resources and reports failed local persistence. A game command interrupted before a complete reply remains uncertain and is never automatically resent.

## Restart and replay

1. Restore and validate the local checkpoint. IDs, historical progress, raw evidence, and interrupted actions are preserved.
2. Archive restored sessions. Start a fresh PlaySession with unknown presence, combat, command availability, score, and equipment. Invalidate old inference leases and gear assessments. Nothing from an old playing prompt activates a new login.
3. Authenticate and observe a playing prompt. Require configured agent, authenticated account/character IDs, player namespace, and game deployment to match recovered evidence before replay. New login/session/stream IDs stay distinct.
4. `RecoveryHandoff` reprojects archived journals in order before the new journal. Since the API has no service epoch/continuity proof, old acknowledgment/expression receipts are conservatively reset on process restoration; exported files are not presumed loaded. Normal in-process reconnection retains its known expression receipts. Retries are bounded and repeat the same replacement expression after an unknown outcome.
5. After a historical stream is accepted, a separate bounded phase clears its command index and confirmed gear-state pointer. No archived bootstrap-completion marker is republished. Only after all required historical work and resets succeed can new evidence be transferred and dependent questions proceed. Old game commands are never part of replay.
6. The evidence adapter seeds subsequent plans from earlier matching agent/account/character/world journal prefixes. Fresh map/mobile index replacement therefore retains recovered historical rooms and encounters, without installing their occupants as current presence. New observations supersede the relevant facts. Different deployments/players do not seed one another's plans.

Unsupported or partially mapped historical evidence stays visible and blocks synchronization, just as live unsupported evidence does. Recovery does not bypass the existing roster, score/combat offload, unassessed-door, or gear-producer gaps. Current game observations are still required before tactical decisions. Unmapped records are not discarded, falsely acknowledged, or compacted to make recovery complete.

## Service lifecycle gap

The inspected companion [controller](E:/IdeaProjects/som-nlp-service/src/main/java/org/springy/som/nlp/km/internal/KmController.java) exposes player query/assert/save routes. Its [service constructor](E:/IdeaProjects/som-nlp-service/src/main/java/org/springy/som/nlp/km/internal/KmEngineService.java) initializes the live session from the configured startup knowledge base. The player-session store is used by export, with no automatic scan/reload of saved player resources, player-resource restore endpoint, or service epoch endpoint. A configured startup KB can be loaded, but successful player export is not automatic player restart recovery.

Runtime journal replay restores supported observations independently of that export. It does not reconstruct all opaque derived KM state or claim to load the server's saved resource. Old query roots are replaced with fresh requests. No companion source, config, tests, builds, or lifecycle behavior were changed.

## Verification

[Persistence regressions](../../tests/test_runtime_persistence.py) cover scoped save transport/validation, independent save/acceptance outcomes, frozen receipts, failed export/backoff, identity changes, atomic write failure, corrupt/version/owner rejection, full ID-preserving reconstruction, pending-action boundaries, partial replies, startup/shutdown, historical replay ordering, retained map indexes, and conservative tactical invalidation. The [actual-KM retained-session test](../../tests/test_km_request_integration.py) checks command and gear pointer resets against the local engine. Neither test opens a game/HTTP socket or changes companion files.
