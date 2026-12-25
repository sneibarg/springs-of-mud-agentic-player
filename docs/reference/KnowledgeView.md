# Typed World Knowledge View

`WorldKnowledge` holds local descriptions, the retained login assertion snapshot, and session-bound KM conclusions. These views inform decisions. Current command availability, room presence, and gear ownership come from live evidence and its runtime guards. See [World Knowledge](WorldKnowledge.md) and [Feedback-driven Gameplay](FeedbackGameplay.md).

## Local and retained views

| Interface | Behavior |
| --- | --- |
| `apply_situation(situation)` | Installs a typed `PlayerSituation` and replaces local command, help, and area descriptions from it. Live WorkingMemory is untouched. |
| `situation`, `situation_frames`, `assertions` | Expose the retained snapshot, read-only frame lookup, and flattened assertions, including unknown slots. |
| `apply_checkpoint(document)` | Loads local descriptions and clears the loaded situation and its login context. |
| `to_review()`, `to_checkpoint()` | Review includes the situation, revisions, and conclusion metadata. The checkpoint view contains local descriptions only. |

## Typed query operations

`GameplayEngine` binds queries with `bind_queries(memory, player, handoff, inputs=...)`. An unbound view returns `unavailable`. Each query accepts `refresh=True` to bypass cache reuse.

| Method | Result value |
| --- | --- |
| `read_commands()` | Ordered command facts with frame, name, nullable category/help, and nullable allowed flag. |
| `choose_area(level)` | Selected area frame, name, and nullable numeric bounds. |
| `route(origin_room_id, destination_room_id)` | Ordered steps with exit frames, directions, destination references, and nullable door requirements. |
| `aggression(origin_room_id, destination_room_id)` | Aggressive and wandering encounter references, route, and route wanderers. Missing sequences yield `incomplete`. An explicit empty wanderer sequence yields `empty` when all sequences are present. |
| `mobile_destination(origin_room_id, goal)` | Search status, historical encounter, last-known room, route, and evidence gaps. |
| `gear_recovery(wanted_item_ids, **options)` | Planning status, nullable strategy, next step, cost, and final-state reference. Options include `action`, `risk`, `reserve`, and `limit`. |
| `provision_supply()` | `ProvisionSupply` with ordered source rows, open shops, food and drink conclusions, evidence gaps, and three index-presence flags. |

`KnowledgeResult` is immutable and carries status, value, request provenance, revisions, and a reason when available. Inspect `status` explicitly. Python truth testing raises `TypeError`.

| Status | Interpretation |
| --- | --- |
| `nil` / `empty` | KM supplied no answer, or the query established an empty result, respectively. An empty route can mean the destination is the current room. |
| `value` / `incomplete` | A typed answer is available, or the view lacks required evidence, respectively. An incomplete result can still carry details. |
| `blocked` | Handoff prevented evaluation, or gear planning returned a blocked conclusion. The request, value, and reason distinguish them. |
| `planned` / `complete` | Gear planning proposed steps, or the queried goal is met. Completed gear plans carry an explicit empty strategy. |
| `stale`, `invalid`, `failed`, `unavailable` | Changed context, malformed input/output, failed evaluation, or missing binding. |

Domain-specific statuses such as `needs-gear-evidence` and `unsupported-goal` are preserved. Nullable fields, explicit false, zero, and empty values retain their meanings according to each decoder. `KnowledgeResult.from_json()` currently lacks a factory for non-null provision results. `ProvisionSupply.from_json()` can reconstruct the value separately. Reconstructed results carry no current-query authority.

## Freshness and KM boundary

The cache is keyed by query intent. Reuse checks the original result object, session/player ownership, evidence and input fingerprints, caller settings, and knowledge revision. Another query can start without invalidating an otherwise current conclusion. A refresh replaces the cached outcome even when it fails. `conclusions` returns a read-only snapshot with stale entries marked, and consumers call `is_current(result)` before using a held value.

Local edits change the lazily fingerprinted knowledge revision. `invalidate(reason)` advances it explicitly, which also invalidates level decision leases. Cache hits leave the query revision unchanged. External KM updates require refresh or invalidation. Checkpoint recovery starts without cached conclusions. See [Inference Requests](InferenceRequests.md).

Decision queries read selected slots and validate projected rows against the corresponding ordered indexes. Some queries first assert request-specific frames in the retained situation. The login assertion snapshot is loaded separately. `KmReader` decodes printed values as data, and generated KM references remain opaque. Production queries honor evidence synchronization. The roster and optional room enrichment stay local, while unresolved transferable records can block evaluation. See [Evidence Handoff](EvidenceHandoff.md).

Run `python -m unittest tests.test_knowledge_view tests.TestSituationKnowledge tests.test_inference_freshness tests.TestProvisions` for local reader, cache, and result coverage. The opt-in KM integration test exercises the typed projections in an isolated retained engine session. See [Inference Requests](InferenceRequests.md).
