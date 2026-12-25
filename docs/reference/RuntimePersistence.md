# Runtime checkpoints and KM export

The runtime tracks three independent outcomes. Handoff records which evidence KM accepted. Player export records that som-nlp-service saved the scoped situation. A local checkpoint preserves runtime state for recovery. Each outcome has its own receipt or status. See [Evidence Handoff](EvidenceHandoff.md).

## Player export

`KmClient.save_player()` posts `{}` to the configured player route, by default `/km/players/{player}/save`. Success requires `ok: true`, the exact starred player name, and a nonblank server-side `file` receipt. The runtime checks the active session around the request and treats the file value as an opaque receipt.

`KmPersistence` uses a one-second request timeout and five-second failure backoff. Periodic export runs no sooner than 30 seconds after the last successful attempt began and skips a matching successful receipt digest. Idle and shutdown bypass the periodic interval and digest check, while still respecting failure backoff. Scoped export works with local checkpoints disabled.

The export captures accepted IDs and expression offsets across archived and live sessions before requesting the save. It records their digest, the accepted IDs, the current journal's contiguous acceptance boundary, and the timestamp and file of the confirmed save. A failed export reports failure while preserving the previous successful receipt and handoff progress. Pending or review-held evidence retains its separate disposition after export.

## Local checkpoint

YAML defaults `runtime.checkpoint_directory` to `state/checkpoints`. Python and mapping construction default to disabled, and YAML accepts explicit `null` to disable it. Paths use the configuration's normal resolution rules. The filename hashes the agent ID, name, account, and character. See [Configuration](Configuration.md).

The version 1 envelope contains a SHA-256 checksum, owner, UTC timestamp, WorkingMemory review, and optional local WorldKnowledge descriptions. It preserves journal source links, identities and domain IDs, review dispositions, receipts, progress, interrupted actions, and archived state such as provisions, training, and wealth. Credentials, live connection/authentication objects, the retained KM assertion snapshot, and typed query caches are excluded.

The drive thread checkpoints on identity activation, observation or enrichment, before a gameplay send, after the outcome, and during maintenance. A journal with records but no bound identity skips the write. Maintenance writes after a confirmed export, on idle or shutdown, or when the periodic checkpoint is due. A failed handoff still allows persistence maintenance to run. A failed checkpoint raises `PlayError`, so a failed pre-send write prevents the command and shutdown still attempts resource cleanup.

The store flushes and syncs a same-directory temporary file, then atomically replaces the checkpoint. Failed replacement preserves the previous file and cleans up the temporary one. A missing file starts empty. An invalid checksum, version, owner, stream, source order, or reconstructed state fails startup and leaves the file available for inspection.

## Restart and replay

1. **Restore history.** Archive the validated sessions and start a fresh `PlaySession`. Prior prompts, presence, inventory, wealth, and inference authority remain historical. Interrupted actions remain in review and are never resent.
2. **Bind the login.** Validate account, character, player namespace, and deployment. Load the retained KM situation before bootstrap or command verification. Description reuse depends on the remote completion marker and verification of a fresh playing prompt and command list.
3. **Replay eligible evidence.** Checkpoint restoration resets journal acceptance and expression offsets because the runtime has no service continuity signal. In-process reconnection retains known receipts. `RecoveryHandoff` drains matching archived journals before live transfer, respecting review and discard dispositions.
4. **Clear historical tactical indexes.** After each archived journal synchronizes, clear its KM command index and confirmed gear-state pointer. Historical replay skips the bootstrap completion marker. Earlier matching journals can seed map, encounter, and provision-source projections. Fresh observations establish current tactical state.

Recovery reprojects supported journal facts through the player API. The runtime does not load the exported resource or recreate all derived KM state from it. Active transferable review can still block replay and dependent questions. See [Evidence Handoff](EvidenceHandoff.md) and [Inference Requests](InferenceRequests.md).

Run `python -m unittest tests.test_runtime_persistence tests.TestRuntimeSessionCleanup` for local export, checkpoint, and replay checks.
