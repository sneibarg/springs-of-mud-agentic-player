# Feedback-driven gameplay

`GameplayEngine` uses `KnowledgeGameplay` to reduce typed conclusions to one proposed command. It rechecks every supporting result with `WorldKnowledge.is_current`, current command availability, session authorization, and local action restrictions immediately before dispatch. No multi-command strategy is queued. The shared `ObservationPipeline` applies the reply before another decision. The existing fresh level question remains the fallback when there is no active advanced objective or supported remembered-source investigation.

## Objectives and precedence

Danger, uninvited threats, and establishing a current room retain precedence. The local runtime APIs `engine.travel_to(room_id)` and `engine.recover_gear(item_ids, reserve=0)` set explicit objectives on `WorkingMemory.session.intent`. Travel requires an already observed room ID; recovery accepts concrete piece IDs and a nonnegative coin reserve. Recovery takes precedence over travel. A recovery objective with no score first requests one score. An explicit objective with insufficient evidence waits. Clearing the wanted list or destination ends that objective. Gear recovery also finishes automatically when a fresh KM `complete` result is corroborated by the latest non-invalidated server gear snapshot: every requested piece must be both owned and equipped in the current room at the current scored level. Completion is checkpointed before a fresh level decision (or queued route) can run in the same step. Missing or stale evidence keeps the recovery objective active. There are no new agent document fields, REST fields, or operator socket commands.

Without an explicit objective, a scored level goal can investigate an observed experience source when a complete current look contains no nonplayers. The historical-mobile query selects a last-known room; it never supplies a live attack target. At that room, the action is `look`. Otherwise the consumer requests a fresh route and aggression assessment. Each selected historical encounter is investigated at most once per session, including an attempted first travel edge. This avoids repeated trips toward an absent or unresolved sighting. Freshly observed occupants enter the existing consider/level loop, with their own encounter identities.

`GameplayIntent` stores objectives, attempted investigations, room/command retry blocks, reserve, and the gear invalidation sequence. Review/`PlaySession.from_json` preserve these across engine recreation; there is no pre-KM snapshot writer. Intent changes participate in inference fingerprints. Runtime checkpoints now preserve these fields; see [Runtime Persistence](RuntimePersistence.md).

## Route actions

A route can propose only its first direction. The first step must match an active ID-addressable local exit from the current room: direction, observed destination, and explicitly false open/unlock requirements must agree with the typed result. The exit frame must belong to the player/observation namespace. Unknown requirements or a required door action pause travel; no door keyword or key ownership is guessed.

The separate typed aggression query must return an explicit empty wanderer sequence and the same route exit sequence. Missing area/wander evidence, known route wanderers, or a different route pauses travel. Empty means no supplied remembered wanderers cover the route; it does not establish that travel is safe or that stationary/unseen threats are absent. Current combat still prevents advanced travel.

A refused direction keeps the origin and records feedback before reconsideration. Closed/locked replies update observed door requirements. `cannot go` revokes that edge's active status. The same room/command is blocked for the rest of the session, including fallback level proposals; a fresh query alone cannot remove a refusal. Complete movement replies establish an observed provisional destination, not the route's predicted room ID. Repeated titles never reconcile identities. Consequently multi-edge travel may pause until identity/map evidence supports another route from the actual observed room.

## Gear proposals and actions

The full typed recovery strategy stays reviewable as a conclusion. Only its first supported step can be executed. All actionable steps require a server-sourced, explicitly confirmed gear state newer than the invalidation boundary, in the current observed room and at the current scored level.

| Step | Additional live requirements |
| --- | --- |
| equip | The piece is confirmed owned, usable, and unequipped, with one unambiguous command keyword. Sends `wear keyword`. |
| take | The current source explicitly confirms availability, access, and permission; its piece identity resolves within a complete current room observation. Sends a numbered selector such as `get 2.sword`, counted among matching visible objects in server order. |
| buy | The source confirms availability, access, permission, price, and a current nonplayer holder. Only one nonplayer may be present because the server buy syntax has no explicit keeper selector. Confirmed coins cover the matching proposed cost and reserve. Sends `buy keyword`. |
| travel | The source's observed room becomes the destination for the same route/aggression checks above. |
| loot / defeat-loot | Retained as proposals. Current text observations do not establish the required corpse identity or combat/loot authorization. |

Listed required pieces must already be owned. Equip/buy keywords must be unique within the supplied piece/source snapshot and a single safe command token. Room pickups instead resolve the intended item ID to `N.keyword` using stored server observation positions and ROM prefix matching. Description-only and model-only items do not participate. An unknown earlier alias or an unverified target prevents dispatch; a partial room cannot license pickup. A known keyword proves a match, while an explicitly complete `selector_keywords` list can establish that another object does not match. Numbered selectors are derived again for each action, not retained as identity. No model description, predicted final state, sent command, or success-sounding text installs ownership, equipment, or a new coin balance.

Gear-changing commands invalidate old gear/source assessments whether they succeed, fail, or return an uncertain response. Death, disarm/loss messages, fresh room observations, inventory, and equipment pages also invalidate unreconciled snapshots. Later execution requires new confirmed input; the raw pages alone cannot renew item identities. A purchase refusal therefore cannot repeatedly spend against an old purse/source assessment.

## Encounter outcomes and experience

`OutcomeObservation` handles complete server observations before the ordinary fold. It records exact `You receive N experience points.` lines. Attribution requires a known character level, one exact `name is DEAD!!` line and one gain in the same response, one engaged/pending current nonplayer encounter, an unambiguous name, complete presence, no observed other player, no uninvited threat, and no group/share/level-change ambiguity. Unsupported associations stay local with a null encounter ID; no later proximity-based pairing is attempted. Partial exchanges preserve raw text only.

A supported experience record maps the concrete encounter's `som-mobile-experience` and `som-mobile-experience-level` with `now-has`. Zero and signed observed yields retain their values. This historical measurement does not predict the next yield. Explicit death and an encounter-bound `They're not here.` remove current presence/freshness and reconcile engagement without deleting historical sightings. Refused commands create local `action_feedback` records and retry blocks linked to the raw server response.

## Remaining evidence boundaries

The existing handoff synchronization barrier remains conservative. Required roster, generic score/combat offload, unapplied gear/room enrichment, or unassessed exit evidence can still block production inference. The ordinary text parsers do not produce confirmed gear-state/source IDs or room-area/wander assessments. Tests supply those explicit contracts; callers must not synthesize affirmative assessments to make an action run. Missing stable room/item identities and assessment producers remain integration gaps, with no companion repository edits in this step.

The socket-free [gameplay regressions](../../tests/test_knowledge_gameplay.py) exercise dispatch and feedback, stale-result rejection, refused moves, absent encounters, purchase failure, equipment loss, conservative experience attribution, and local state reconstruction. The [actual KM test](../../tests/test_km_request_integration.py) verifies typed aggression outcomes in one retained engine session. These do not claim live game/service validation.
