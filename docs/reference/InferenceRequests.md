# Fresh Inference Requests

The runtime evaluates decisions against a captured session and input state. Each evaluation gets a new request ID, even for identical inputs. Builders use it to name any frames they create, and repeated `expressions()` calls on one question are deterministic. Typed reads may reuse a current cached conclusion without starting an evaluation.

## Request lifecycle

1. **Begin.** `InferenceCoordinator` checks session and player ownership and requests bounded handoff synchronization before allocating a request. Pending transferable work or active transferable review can block this step. The request records its kind, session, player, input and goal revisions and hashes, and the journal length at synchronization. See [Evidence Handoff](EvidenceHandoff.md).
2. **Evaluate.** The coordinator checks freshness before and after each retained KM call and checks answer count, success, and reasoning errors. `PreparedQuestion.query_start` explicitly separates assertions from reads, including reads that begin with forms other than `(the ...)`. Isolated level questions can use a baseline batch. Bound queries use the player's retained situation.
3. **Apply.** The level loop accepts the exact result object from the active evaluation once, applies notch/cooldown feedback, and captures the resulting inputs in an action lease. Dispatch rechecks the lease, authorization, and local command guards. Failed evaluations require a new request ID. See [Feedback-driven Gameplay](FeedbackGameplay.md).

The input fingerprint covers the journal and its acceptance set, room and combat state, progress, available commands, encounter history, intent, wealth, provisions, and the local knowledge snapshot and revision. A separate fingerprint covers the caller's configuration or query intent. Changes can invalidate results even without a new journal entry. Provision and training proposals also check their own local context at dispatch.

## Typed conclusions

`KnowledgeQueries` caches conclusions by query kind and intent. Reuse requires the same cached result, current knowledge revision, valid session and player, matching input fingerprints, and a clear pending journal. A forced refresh evaluates a new request. A held route conclusion can remain current while a separate aggression query runs because `context_current()` checks its context independently of the latest active request. Each supporting conclusion is checked again before dispatch. See [Knowledge View](KnowledgeView.md).

| Question | Inputs and results |
| --- | --- |
| Level | Copies goal, progress, combat, exits, and encounter readings into request frames. Empty reading membership is explicit. Only fresh, recognized considers supply outlooks. The reading sequence is safe, then even, then risky, then fatal, then readings with no fresh outlook, and each group is ordered by lowercase name. A room that has produced a kill projects `som-repop-room`. The question also reads `som-pace`. |
| Commands | Reads the retained command index and its projected rows directly. Current server availability still governs dispatch. |
| Area | Uses a level projection and the retained area index to read fitting and selected areas. |
| Route and aggression | Use observed origin and destination IDs to query a route and a separate assessment of wanderers along it. |
| Historical mobile | Uses the level goal, progress, and origin to look up a remembered encounter and destination. |
| Gear recovery | Reads a strategy from wanted piece IDs, action, risk, reserve, transition limit, and the indexed confirmed gear state. |
| Provisions | Uses a fresh `Som-Provision-View` and retained shop, food, and drink indexes to read supply options and evidence gaps. |

Operator review and checkpoints preserve request metadata for inspection. After recovery, gameplay needs a fresh evaluation before it can act on a conclusion. Request frames in KM remain historical. See [Runtime Persistence](RuntimePersistence.md).

## Verification

Run `python -m unittest tests.test_inference_freshness tests.test_knowledge_view tests.test_knowledge_gameplay` for local lifecycle, cache, and dispatch coverage.

The opt-in `tests.test_km_request_integration` evaluates requests in a retained player situation in an isolated JVM. Set `SOM_KM_SOURCE` to the companion source checkout and provide its cached Clojure dependencies. The test skips when the source variable is absent. `SOM_KM_JAVA` can select the Java executable ahead of `JAVA_HOME` and PATH. This verifies the companion library through the local harness.
