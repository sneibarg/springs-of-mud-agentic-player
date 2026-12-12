# Evidence Handoff

EvidenceHandoff submits [typed mapping plans](KmEvidence.md) on the existing drive thread. It runs after bootstrap or restored command verification, periodically, before a knowledge-dependent question, on the play-to-idle transition, and during graceful shutdown. PlayerControl supplies maintenance callbacks while idle. While handoff/recovery remains pending, GameplayEngine maintenance may send a synchronized Enter after 30 seconds without game input to prevent idle disconnection. It does not send one during shutdown or overtake a pending game response. Handoff itself remains a bounded KM sender, and no background knowledge writer is added. See [bootstrap keepalive](Bootstrap.md).

## Session authorization

Production first validates the enabled agent against the authenticated account and its returned character entry, including exact opaque account/character IDs and the configured KM player spelling. A playing prompt activates SessionBinding. SessionIdentity stores agent ID/name, account ID/name, character ID/name, player name, deployment key, and a random session ID equal to the evidence stream ID. The deployment key combines normalized auth origin and effective telnet endpoint. Connection and authentication objects are retained only as in-process guards and are excluded from review JSON.

The binding checks active account, character, connection, authentication object, deployment, agent identity, and memory ownership before and after player KM calls. Bootstrap and restored command exchanges are also checked once the prompt binds the connection. Gameplay checks authorization before observing/acting and before using results. A changed or disconnected connection suspends the old engine. No mismatch is silently relabeled as the configured agent.

Forced bootstrap and idle/play reuse the same binding for an unchanged connection. A new login creates a fresh PlaySession and stream, leaving the old session and its pending journal in `WorkingMemory.prior_sessions` for review under the original identity. Old-session tactical evidence is not automatically replayed into the new session. A serialized identity has no live connection/authentication references and cannot restore authority. Durable checkpoint validation and historical replay are later work.

## Batches, receipts, and retry

Each pass has observation, expression, elapsed-time, and per-request limits. Each request receives the lesser of its timeout limit and the remaining batch budget. The deadline is checked between planning and remote calls; an in-flight request is bounded by the HTTP transport timeout rather than an asynchronous cancellation. Projection is resumable between records and has a separate per-pass record limit. If replay consumes the budget, its cursor and completed plan remain available to the next pass instead of restarting the prefix. A single mapping operation remains synchronous; its result is retained even when that operation exceeds the deadline, and submission waits for a later pass.

HandoffState belongs to PlaySession. It records the selected player, deterministic plan hashes, next-expression offsets, unsupported/partial review reasons, the contiguous acceptance boundary, and the last error. A successful HTTP response counts only when its KM result is ok and has no reasoning errors. An observation is acknowledged only after every expression of a fully mapped plan succeeds and the identity guard still passes. Partial mappings enter operator review before any new expressions from that plan are submitted and are never acknowledged as complete.

A failure stops the batch immediately. Earlier record acceptance and expression receipts remain intact; the failed expression stays pending. A timeout has an unknown remote outcome, so that same expression is retried after backoff with the same identity/replacement operation. Later expressions do not overtake it. Recreated coordinators on the same in-process session keep the receipts. A changed in-flight plan hash is rejected and requires controlled reprojection.

Fully mapped unchanged command observations may contain zero expressions. They are acknowledged under the same identity guard after earlier supported work has been submitted, without another HTTP request. This does not acknowledge any earlier unsupported gaps or bypass the contiguous acceptance boundary. Command help/model plans publish only changed descriptions and any changed availability index, avoiding a full-catalog rewrite per help page.

Plan receipts also bind a rolling fingerprint of their immutable historical/live evidence prefix. Changing a dependency rejects an in-flight receipt even when an incremental plan would happen to emit the same expressions. Projection rebuilds reconstruct this fingerprint deterministically; appended later evidence cannot alter an earlier receipt.

Unsupported records are retained and reported. Valid expressions from a partial mapping can be submitted once, with their completion retained, while that record remains pending. Completed partial plans and unsupported records are skipped on later passes so they cannot repeatedly overwrite indexes published by newer evidence. Their cached reasons remain visible. Repair requires new evidence or a controlled adapter migration; automatic hot re-planning of an older blocked record is not implemented.

The pending-volume trigger counts only unblocked records that can still be processed. An all-blocked backlog returns `blocked` without opening/logging another empty batch, even when its total exceeds the volume limit. A ready bootstrap-completion marker remains eligible for publication. Small amounts of new evidence follow the normal interval; enough unblocked new evidence triggers an immediate bounded pass. Query gating, blocked reasons, receipts, and the acceptance boundary remain intact. The drive-thread keepalive continues independently of these no-work returns.

Once a batch begins, any remaining unblocked backlog makes the next periodic pass immediately eligible, including when it falls below the volume threshold. Each continuation still obeys expression, observation, projection, time, and request limits. Failure backoff retains priority. After the backlog drains or becomes entirely blocked, normal cadence resumes for newly arriving work. Thus the last few records do not incur repeated 30-second waits, and known blocked records do not create a busy loop. Required bootstrap mapping gaps also update the attempt's explicit `blocked` status; incomplete collection retains its missing-stage error.

The acceptance boundary advances only across a contiguous prefix of eligible records. Later accepted work cannot conceal an earlier pending gap. Live room, command availability, encounter, combat, and progress state is preserved after handoff. Accepted records remain retained for deterministic reconstruction. The in-process EvidenceProjection cursor folds each unchanged prefix record once while advancing, retaining the latest plan and projection indexes. It does not retain every historical expression plan. Automatic journal compaction requires a sufficient durable checkpoint/base projection and is deferred.

## Inference and completion

Before a KM-dependent level question, GameplayEngine requests a bounded synchronization pass. A backlog, failure/backoff, partial mapping, or unsupported eligible record prevents that question. This initial gate conservatively requires all eligible pending records rather than attempting dependency filtering. Fresh local emergency, look, and initial score behavior remains available while session authorization is valid. A changed identity stops even those actions.

BootstrapCompletion is invoked through the same bounded sender after its required records have been accepted. Marker reset and completion errors remain retryable. Snapshot saves and command-only publication no longer bypass the coordinator in the production setup. Unassessed exit prerequisites, score/combat projection gaps, and unsupported selected facts can still leave bootstrap/inference pending. New roster observations and optional room interpretation stay local; command enrichment remains transferable and required during bootstrap. Those mapping gaps remain explicit. [Fresh inference requests](InferenceRequests.md) now replace reused LevelQuestion frames and validate every result against its captured session/inputs, without falsely acknowledging unsupported records.

## Policy and persistence limits

| Default | Value |
| --- | --- |
| Periodic interval | 30 seconds |
| Pending-volume trigger | 32 unblocked eligible observations |
| Observations considered per pass | 8 |
| Prefix records projected per pass | 128 |
| Successful expressions per pass | 64 |
| Batch time budget | 2 seconds |
| Handoff request timeout | 1 second, reduced to remaining budget |
| Retry delay | 5 seconds |

HandoffPolicy is an immutable validated value with `from_json` for injected runtime configuration. The current agent service contract exposes no handoff tuning section. Production uses these conservative fallback defaults; no unsupported agent fields or companion schema changes were added. Ordinary tuning can move to the agent document when that contract supports it.

Query-triggered passes bypass periodic cadence but respect failure backoff. Bootstrap, idle-transition, and shutdown passes permit one bounded attempt even during backoff. Idle periodic passes continue normally. Shutdown after interrupted but bound bootstrap also attempts handoff even when no engine was constructed. If identity validation fails, pending data remains in memory and no knowledge write occurs.

Handoff receipts, archived sessions, identity, and pending evidence appear in operator review and are saved by runtime checkpoints. KM acceptance is not a player-export receipt. The API supplies no service epoch; process recovery conservatively reprojects supported observations. Automatic loading of exported player resources remains a service lifecycle gap. The retired pre-KM snapshot stores are not used.

## Checkpoint recovery

RecoveryHandoff drains validated historical journals before the new session journal. Process restoration resets receipts because the service has no continuity/epoch proof; normal in-process reconnection preserves known receipts. Historical replay skips bootstrap completion and clears old command/gear indexes in a separate phase. The adapter seeds new plans from earlier matching owner/world journals to retain the recovered map and encounter indexes. Runtime checkpoints and player export remain distinct from acknowledgment; see [Runtime Persistence](RuntimePersistence.md).

## Resumable projection

KmEvidenceAdapter accepts an optional `proceed` callback for bounded replay. A `None` result means the requested plan is not ready; it does not mean unsupported or accepted. EvidenceHandoff shares the projection-record allowance and deadline across the whole batch. Identity guards run between projection records and after planning, as well as around remote calls. Mapping pauses do not create remote receipts, acknowledge evidence, mark it blocked, or trigger failure backoff.

The cursor seeds historical owner/world journals incrementally before advancing through the live prefix. Repeated retries use the same immutable plan; appended later evidence cannot change that earlier plan. Replacing/truncating a cached prefix, changing a historical stream, changing the journal/player namespace, or requesting an older uncached plan rebuilds the disposable projection. Stream order, source provenance, malformed-record isolation, and in-flight plan hashes remain enforced. Copy-on-write mapping containers replace full projection deep copies; malformed command, room, and gear-source records roll back their changes.

The cursor is not persisted. Recreated coordinators reconstruct it in bounded chunks while preserving validated expression receipts; runtime recovery retains its separate receipt-reset policy. Unsupported mappings and their query gates are unchanged. Prefix validation and journal bookkeeping remain synchronous linear scans, and a single exceptionally large record is not preempted mid-mapping. These are bounds on cooperative progress rather than hard real-time cancellation.

Unsolicited frames containing only recognized background notifications or a playing prompt remain local raw evidence in the shared ObservationPipeline, including frames ingested by idle gameplay polling. Fragment sources and the latest prompt are preserved. Unknown or mixed text, active command replies, pending actions, and combat events still undergo semantic observation. This prevents idle healer notifications from adding unsupported work and historical reading views during a draining handoff. Logs report local-only retention. Expression offsets and accepted sequence progress distinguish a long bounded drain from retries of the same work.

## Operator review queue

Indeterminate observations and unsupported/partial mapping plans are quarantined in `EvidenceJournal.review`, outside `pending()`. Existing blocked records are migrated on the next authorized maintenance pass. The immutable journal, source provenance, existing expression receipts, and acceptance boundary remain intact. The review disposition is independent of `accepted_ids`. No new partial-plan assertions are submitted; expressions accepted before migration cannot be retracted by a local discard.

Active transferable review items keep dependent queries explicitly blocked, while supported handoff work continues. Raw healer notifications remain reviewable without blocking queries. When only review work remains, maintenance returns without another planning/submission batch. The operator commands described in [Operator Control](OperatorControl.md) list, inspect, and discard current or archived items. Discard removes the item from active review and automatic query gating, but preserves an audit disposition and does not satisfy required bootstrap acceptance. Checkpoint recovery retains these decisions.
