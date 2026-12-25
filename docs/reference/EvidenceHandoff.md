# Evidence Handoff

`EvidenceHandoff` sends typed journal mappings to the player's KM situation on the drive thread. It runs after bootstrap or restored command verification, during periodic maintenance in play and idle, before dependent inference, on transition to idle, and during graceful shutdown. Shutdown can attempt handoff after an interrupted but bound bootstrap even if no engine was created. See [KM Evidence](KmEvidence.md) and [Bootstrap](Bootstrap.md).

## Session authority

`SessionBinding` validates the enabled agent, authenticated account and returned character, configured KM player, and connected transport. A playing prompt activates the session identity. The identity records the agent, account and character IDs, player name, deployment key (effective auth URL and telnet endpoint), and journal stream ID. Live connection and authentication objects serve as in-process guards and are excluded from review and checkpoints.

Handoff checks ownership before and after KM calls, between projection records, and before acknowledging evidence. A changed connection, authentication, deployment, or memory session invalidates the binding. Forced bootstrap and idle/play can reuse an unchanged binding. A newly bound login gets a fresh session and archives prior evidence under its original identity. See [Authentication](Authentication.md).

## Batches and receipts

| Default policy | Limit |
| --- | --- |
| Periodic interval | 30 seconds |
| Immediate volume trigger | 32 runnable observations |
| Observations considered per pass | 8 |
| Prefix records projected per pass | 128 |
| Successful assertions per pass | 64 |
| Batch budget | 2 seconds |
| Assertion timeout | 1 second, capped by the remaining batch budget |
| Failure backoff | 5 seconds |

Production uses these `HandoffPolicy` defaults. The agent service has no handoff tuning section. A runnable backlog left after a bounded pass makes the next periodic pass eligible immediately. Query passes bypass the periodic interval and respect backoff. Bootstrap, idle-transition, and shutdown passes can attempt one bounded batch during ordinary handoff backoff. Recovery has its own backoff.

A fully mapped observation is acknowledged after every expression succeeds, KM reports no reasoning errors, and the binding still passes. An unchanged observation can have a valid zero-expression plan. Receipts record the next expression offset and a plan hash that includes the immutable evidence prefix. A failure ends the batch, retains earlier receipts, and retries the same unconfirmed expression after backoff. A changed in-flight plan requires controlled reprojection. `accepted_through` stops at the first unaccepted transferable record even when later records are accepted.

Projection folds matching historical streams and the live prefix with a disposable cursor. Planning can pause between records and resume on the next pass without creating receipts or triggering backoff. Changes to the cached prefix or historical streams trigger reconstruction. The batch deadline is cooperative. A single mapping or bookkeeping scan runs synchronously.

## Review, inference, and bootstrap

Unsupported and partial mappings move to `EvidenceJournal.review` before any new expressions from those plans are submitted. Stored blocks from older sessions are moved into review on an authorized pass. Original records, sources, and prior expression receipts remain available. Supported work continues, and a review-only backlog skips another batch unless a bootstrap marker is ready to publish.

Active transferable review records and unsynchronized work block dependent KM queries. Local background records, such as healer notifications retained for review, carry no query gate. Authorized local observation and emergency behavior can continue. During play or idle maintenance, pending evidence, active review, or recovery can trigger an Enter keepalive after 30 seconds of inactivity at a clean prompt boundary. Shutdown skips keepalive. See [Inference Requests](InferenceRequests.md).

Operators can inspect or discard current or archived review records. Discard clears the active review gate and preserves the audit disposition. It leaves earlier KM assertions and acceptance unchanged. After every required record is acknowledged, the same bounded sender can publish the bootstrap completion marker. A discarded required record still prevents that attempt from completing. See [Operator Control](OperatorControl.md) and [Bootstrap](Bootstrap.md).

## Recovery and persistence

`RecoveryHandoff` validates archived evidence against the active agent, account, character, KM player, and deployment. It drains recovery-pending journals before live evidence. Process restoration resets acceptance and expression receipts because the service exposes no continuity proof. In-process reconnection retains known receipts. Review and discard dispositions survive either path.

Historical handoff skips bootstrap-marker publication. After each historical journal synchronizes, a separate phase clears the KM command index and confirmed gear-state pointer before live handoff proceeds. Matching archived journals can seed recovered map and encounter projections. Fresh observations establish tactical authority for the new session.

Evidence acceptance, KM player export, and local checkpoint writes are separate outcomes. Export confirms a save to the service, while loading that export is a separate service lifecycle step. See [Runtime Persistence](RuntimePersistence.md).
