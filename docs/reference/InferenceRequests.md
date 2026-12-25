# Fresh Inference Requests

Provision queries allocate fresh `Som-Provision-View` roots. ProvisionState participates in input fingerprints. Local provisioning proposals also capture/recheck their provision context at dispatch, so changed needs, inventory, contents, or attempts cannot authorize an earlier choice. See [Provisions](Provisions.md).

Every LevelQuestion now owns unique goal, progress, view, and reading frames. RouteQuestion, AggressionQuestion, and RegearQuestion use the same request mechanism for route, danger-view, gear-goal, and regear roots. Repeating `expressions()` on one question is deterministic; a new question/request receives a new UUID even when its inputs are identical. No production level question reuses the former Goal/Clock/View/Mobile frame names.

## Request and result context

InferenceRequest records request ID, question kind, session ID, player name, evidence/input revision, goal/configuration revision, input and goal hashes, and the synchronized journal sequence. InferenceState belongs to PlaySession and exposes the latest context, revisions, status, and error in operator review. Request context and state support local `from_json` reconstruction; they do not grant authority to resume an old request or restore a live connection.

InferenceCoordinator captures the active PlaySession and identity. Before allocating a request it validates ownership and requests bounded handoff synchronization. It fingerprints all current tactical/progress/command state, the journal stream/sequence/acceptance set, encounter/consider and map history, local world knowledge, and the caller's goal/configuration inputs. Fingerprints are checked whenever a request is allocated, evaluated, accepted, or used for an action; changed hashes advance monotonic input or goal revisions. This conservative validation also catches direct state changes that did not append a journal record.

The coordinator checks the context before and after each player assertion/query. It rejects a changed session, player, input set, goal, synchronization state, superseding request, incomplete result set, or failed KM result. An InferenceResult keeps immutable answers beside the exact request context. Only the matching result object from the active evaluation can be accepted, once. Reconstructed, older, or superseded results cannot be applied through that coordinator. A failed attempt requires a new request identity rather than reusing partially populated frames.

LevelQuestion copies progress, combat, readings, exits, and goal inputs before generating expressions. Empty reading membership is explicit, and stale readings have no outlook. Freshness requires a recognized consider outcome. Knowledge-dependent level inference runs through the retained player routes. Baseline evaluation is available only for an isolated level question; it is rejected for a bound/handoff-backed session and for route/aggression/regear queries.

## Applying decisions

GameplayEngine validates the result before applying notch/cooldown feedback. The coordinator then records an action lease against the resulting inputs, accounting for that feedback. The engine checks the lease again at the command boundary; a newer score, room, command list, goal, or other relevant input prevents dispatch. Existing current-target, command availability, combat, and prohibited-command checks still apply. Identity authorization is checked separately around production calls/actions.

Request metadata appears in review/runtime checkpoints, but historical metadata cannot restore executable leases. The pre-KM memory/knowledge persistence paths have been removed. Old KM request frames remain historical in the retained situation. There is no verified pruning or durable request recovery workflow in this step.

## Additional question builders

| Builder | Fresh roots and query inputs |
| --- | --- |
| RouteQuestion | Som-Route root with caller-supplied origin/destination room IDs mapped into the player's room namespace; reads exits and directions. |
| AggressionQuestion | Som-Aggression-View root with origin/destination room IDs; reads aggressive/wandering mobiles and route wanderers. |
| RegearQuestion | Som-Gear-Goal and Som-Regear-Request roots, wanted piece IDs, action/risk, reserve, transition limit, and the currently indexed confirmed gear state. |

These builders prepare player-scoped questions for the typed WorldKnowledge view and later gameplay integration. They do not issue travel/acquisition commands or install predicted gear ownership. A caller using InferenceCoordinator supplies current question intent/settings through its inputs callback so goal/configuration changes invalidate results. The [typed knowledge view](KnowledgeView.md) now consumes route/regear and historical-mobile questions and interprets their results. The [feedback-driven consumers](FeedbackGameplay.md) now integrate these conclusions with the existing level loop. Every supporting typed result is checked again before dispatch; local intent and feedback are fingerprinted.

## Actual KM verification

`tests.test_km_request_integration` starts an isolated JVM using the companion's source and cached Clojure dependencies. It loads the component library once and evaluates every assertion/query in one retained player situation. It has no HTTP listener, game session, companion build, dependency download, or companion file write. Scenarios verify a changed score, a vanished mobile at the same score, a removed route edge, changed aggression, and newly equipped gear using fresh request roots without restarting KM.

Run explicitly with the companion checkout and a working JDK:

```powershell
$env:SOM_KM_SOURCE = 'E:/IdeaProjects/som-knowledge-machine'
$env:SOM_KM_JAVA = '<JDK directory>/bin/java.exe'
.venv/Scripts/python.exe -m unittest tests.test_km_request_integration
```

The test is skipped when SOM_KM_SOURCE is absent. SOM_KM_JAVA overrides JAVA_HOME and PATH lookup. Cached versions match the inspected companion deps.edn and are checked before execution; no dependencies are installed by the test. On the implementation machine the PATH Java launcher stalled, while the direct JDK 21 executable completed the retained-session scenarios successfully.

## Remaining boundaries

This change does not relax [handoff](EvidenceHandoff.md) requirements or claim every pending evidence kind is mapped. Unassessed doors, score/combat offload fields, and unsupported selected evidence can still block production synchronization. New roster and optional room enrichment records stay local and do not gate it. The new progress snapshot makes an executed question fresh; it does not acknowledge an unmapped journal record. Typed result distinctions and view invalidation are implemented in [WorldKnowledge](KnowledgeView.md). Relevant-input synchronization remains conservative; unsupported pending records are not bypassed. Feedback-driven route/mobile/gear consumers are integrated; runtime checkpoints and independent KM export are described in [Runtime Persistence](RuntimePersistence.md). The actual engine test verifies local library semantics, not live som-nlp-service or gameplay integration.

InferenceCoordinator.context_current validates a held knowledge conclusion without requiring its request to remain the latest active evaluation. It does not supersede a different current request. Knowledge generation is included in fingerprints, and PreparedQuestion explicitly marks read expressions that do not start with the.
