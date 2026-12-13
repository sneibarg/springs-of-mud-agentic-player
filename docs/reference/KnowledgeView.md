# Typed World Knowledge View

WorldKnowledge keeps its local bootstrap/snapshot lookups and exposes a separate, session-bound KM query view. Pre-KM JSON/REST snapshot persistence and migration have been removed. Typed facts and conclusions are read models with request provenance; they never grant current command availability, room presence, travel success, or gear ownership.

## Public operations

| Operation | Result value |
| --- | --- |
| apply_checkpoint(document) | Atomically replaces the local checkpoint view after parsing; does not observe live WorkingMemory. |
| apply_situation(situation) | Atomically installs a typed PlayerSituation and projects command/help/area descriptions; never observes live memory. |
| situation / situation_frames / assertions | The login assertion snapshot, its immutable frame lookup, and flattened typed assertions, including unknown slots. |
| read_commands(refresh=False) | Ordered CommandFact tuple with frame, name, nullable category/help, and nullable allowed flag. |
| choose_area(level, refresh=False) | AreaChoice with selected frame/name and nullable numeric bounds. Listing alone never marks an area explored. |
| route(origin_room_id, destination_room_id, refresh=False) | RoutePlan containing ordered RouteStep values, destination frames, and nullable open/unlock requirements. |
| aggression(origin_room_id, destination_room_id, refresh=False) | AggressionAssessment with nullable aggressive, wandering, route, and route-wanderer sequences; explicit empty differs from incomplete evidence. |
| mobile_destination(origin_room_id, goal, refresh=False) | MobileDestination with search status, encounter frame, last-known room, route frames, and evidence-needed frames. |
| gear_recovery(wanted_item_ids, action, risk, reserve, limit, refresh=False) | GearRecovery with planning status, nullable strategy, proposed GearStep values, next step, cost, and projected/unchanged final-state reference. |
| invalidate(reason) / is_current(result) | Explicit invalidation and current-context validation. |
| conclusions / to_review() | A read-only, freshness-checked conclusion snapshot, or JSON-compatible local data and conclusion metadata. |

The query view is bound with `bind_queries(memory, player, handoff, inputs=...)`. GameplayEngine establishes this binding for its production player, with current goal/risk configuration inputs. A caller without a binding receives an unavailable result. The existing command/help/area/player lookups remain local views; `to_checkpoint` is used only by runtime recovery. A KM CommandFact is a projection with frame/provenance and unknown fields, not another mutable command catalog.

Each operation returns an immutable KnowledgeResult with kind, status, typed value, InferenceRequest, local knowledge revision, query revision, origin, query key, and reason. Domain facts/results have `from_json` boundaries. Reconstructed results cannot become current merely by matching their serialized contents. Python truth testing is disabled: inspect status explicitly instead of treating nil and an empty result as the same outcome.

## Meaningful result states

| State | Meaning |
| --- | --- |
| nil | KM supplied no answer. This does not prove a negative, such as an unreachable destination. |
| empty | A supported ordered sequence has no members. An empty route can mean already at the destination. |
| value | A typed fact, selected destination, or nonempty route is available in this context. |
| incomplete | Required evidence is missing; mobile evidence-needed frames remain explicit. |
| blocked | A planning conclusion is blocked, or synchronization prevented a query. Request/value/reason distinguish those cases. |
| planned | A supported proposed gear strategy exists; no real acquisition/equip action has occurred. |
| complete | The queried goal is already met, including an explicit empty completed gear strategy. |
| stale | Session, observations, goal/configuration, or explicit knowledge generation changed. |
| invalid / failed / unavailable | A malformed result/input, failed reasoning/transport, or missing binding. These never become empty success. |

Other supported gear planning statuses, such as inconsistent, needs-gear-evidence, incompatible-goals, and unsupported-goal, are preserved. Nil field values stay None; false flags stay False; zero coins and empty text stay explicit values. Unknown door requirements are not changed to false. Historical mobile destinations do not become current sightings, and a proposed final gear state is only a reference, never a WorkingMemory update.

## Narrow queries and revision checks

KnowledgeQuestions prepares constant-shape queries over selected slots and row projections. Command reads ask for the command index and selected command fields. Area choice asks only for candidates and the selected area. Route reads return the exit sequence and projected step fields. Mobile search reads its status, target, last room, route, and evidence gaps. Gear queries read planning status, strategy, projected step fields, next step, cost, and final-state reference. These decision queries do not download the entire KM situation. Login initialization separately reads its stored assertions once; see [World Knowledge](WorldKnowledge.md). Cache hits make no remote request.

PreparedQuestion identifies the assertion/query boundary explicitly, so conditional and tuple-valued read expressions use the query route too. Row projections guard has-value before forall-seq: iterating over nil is a KM reasoning error, while an empty sequence is valid. Row membership/order is checked against the indexed sequence before facts are returned. Anonymous KM-generated frames, such as gear steps, remain opaque references rather than becoming executable text.

WorldKnowledge.revision lazily fingerprints local snapshot content, detecting direct collection or record edits as well as normal remember methods. Explicit invalidate increments that generation even if snapshot bytes are unchanged. Query revision counts fresh query attempts; cache hits do not advance it. Inference fingerprints now include the knowledge generation, so manual invalidation also revokes an existing level decision lease.

Caches are keyed by question intent, with immutable values and the original coordinator context. Validation compares session/player ownership, accepted evidence and state fingerprints, caller configuration, and local knowledge revision. Another unrelated query does not invalidate a still-current fact simply because it became the latest active inference request. Input changes invalidate conservatively rather than relying on a narrow dependency graph. The public conclusions snapshot marks invalidated entries stale; a previously held immutable result must still pass is_current before use. Refresh replaces the old result even when the refreshed query fails.

## Structured KM boundary

KmReader reads the printed KM subset as data: lists, :seq/:args rows, nil, integers, rational numbers, strings with Common Lisp escapes, and barred/unbarred symbols. It distinguishes quoted text from symbol/boolean/frame values. It recognizes both caller frames and anonymous generated frames. It rejects trailing/truncated input, reader macros, excessive nesting/nodes, and inappropriate field types. It never evaluates returned syntax or interpolates returned references into new queries.

LevelQuestion now uses this reader instead of the attempt regex. Nested sequences, escaped quoted targets, backslashes, and multiword categories decode once; malformed rows fail rather than yielding partially parsed commands. LevelAttempt receives decoded argument text and does not strip literal quotes a second time.

## Boundaries and verification

The existing handoff requirements remain in place. Unsupported required roster/offload/enrichment evidence can still return a blocked synchronization outcome; this view does not acknowledge it or silently fall back to baseline. Query-derived facts, caches, revisions, and conclusions are excluded from local checkpoint descriptions. External KM changes require explicit refresh/invalidation under the single-writer contract; no service-epoch detection or durable cache recovery is claimed.

The [feedback consumers](FeedbackGameplay.md) now validate typed route/mobile/aggression/gear conclusions before executing one supported action. Query methods themselves remain read operations. The opt-in actual-KM test now checks all six typed projections, including empty/dangerous/incomplete aggression, including nil-safe blocked gear, empty completion, and a generated planned equip step, in the same isolated retained engine session. It reads the companion source/library and cached dependencies without modifying that checkout or contacting shared services. Reader/cache tests additionally cover stale results, failed refresh, absent/empty distinctions, quoted values, and checkpoint isolation.
