# Feedback-driven gameplay

`GameplayEngine` drains queued output, chooses at most one command, and folds its reply before another decision. Knowledge proposals must pass session authorization, current command availability, local action restrictions, and freshness checks for every supporting KM result. Provision and training proposals also recheck their local context. If an exchange is interrupted, the runtime retains the partial reply and pending action. See [Play](Play.md) and [Inference Requests](InferenceRequests.md).

## Decision order

1. Handle low health in combat and uninvited threats. Hold while combat remains active and record that hold. Refresh the room when needed outside combat.
2. Evaluate provisioning, then training, then exploration. Each active branch can take the step before a travel, gear, or level objective. See [Provisions](Provisions.md) and [Operator Control](OperatorControl.md).
3. With a bound player, evaluate explicit gear recovery before travel. `engine.recover_gear(item_ids, reserve=0)` stores piece IDs and a nonnegative reserve. `engine.travel_to(room_id)` requires an observed room ID. Gear recovery with no score first requests one when possible. An unresolved explicit objective can hold the step.
4. For a scored level goal, a complete current room with no nonplayers and an attributed experience record can trigger a remembered-source investigation. The historical encounter supplies a place to look or route toward. A dispatched look or first travel edge marks the encounter investigated for the session. Otherwise the engine can fall back to a fresh level question. When that question names no executable command and is not a deliberate wait, the engine saves if this level has no checkpoint yet, then sends `recall`, then `where`. A blocked `kill` or `consider` continues to an untried exit, then that same leave. A room that has produced a kill, at a wait pace, keeps the exit untried and still uses the leave. A met goal stays a wait. That room also stays a wait when the pace is ahead, on, open, or sampling and the view names an untried exit. Combat, a repop wait, a hunt with nothing to send, a refused command with no fallback, and a met goal record hold, yield, blocked, or goal on the session intent.

Objectives, investigations, refusal blocks, the latest empty-step outcome, and gear invalidation survive engine recreation and are recorded in checkpoints. Recovery requires fresh tactical observations. See [Runtime Persistence](RuntimePersistence.md).

## Route and movement feedback

A route proposes its first direction only. The typed exit must resolve to an active local edge in the current room with the same direction and an observed destination. Both the edge and the typed step must explicitly require neither opening nor unlocking. The separate aggression query must return an explicit empty wanderer assessment for the same route. That result covers remembered wanderers and leaves stationary or unseen threats unassessed. Combat prevents advanced travel.

A recognized movement refusal restores the origin. Closed or locked replies update door requirements, and a no-exit refusal can deactivate the edge. Recognized command refusals add a room-and-command retry block consulted by knowledge proposals and fallback level actions. A complete movement reply establishes the observed destination independently of the predicted route endpoint, so the next edge needs support from the room actually observed.

## Gear recovery

Gear proposals require a confirmed server `gear_state` newer than the invalidation boundary and tied to the current room and scored level. A fresh KM `complete` result clears the objective only when the latest valid snapshot confirms every requested piece is owned and equipped. The engine checkpoints that change before considering travel or another decision.

| Step | Live requirements |
| --- | --- |
| Equip | A confirmed owned, usable, unequipped piece with a unique keyword can produce `wear keyword`. |
| Take | A fresh room source must confirm availability, access, permission, and required pieces. A complete room observation must resolve the exact item to a numbered selector such as `get 2.sword`. |
| Buy | A fresh shop source must confirm availability, access, permission, price, and required pieces. The holder must be the sole current nonplayer. A unique keyword and snapshot balance covering the price and reserve can produce `buy keyword`. |
| Travel | Resolve the fresh source's room and apply the same route and aggression checks. |
| Loot or defeat-loot | These remain typed proposals pending corpse identity and combat or loot authorization. |

Selectors use visible object positions and ROM prefix matching. Unknown preceding aliases prevent a reliable ordinal. Gear-changing replies, inventory and equipment pages, fresh room observations, and death or loss notices can invalidate snapshots. Ordinary wealth tracking records actual balances, typed owned assets, and buyer quotes. Gear recovery still requires its piece-level state and source contracts. See [Working Memory](WorkingMemory.md) and [Wealth](Wealth.md).

## Encounter feedback and KM acceptance

The observation pipeline classifies complete frames, folds room and event state, then applies outcome feedback. Quoted speech and help examples are excluded from live outcomes. A uniquely named death or encounter-bound `They're not here.` can remove current presence and freshness while retaining the historical sighting. Feedback records retain links to the raw reply.

Each exact experience line is recorded. Attribution requires a known level, one death and one gain in the same response, one uniquely matched engaged or pending kill target, complete current presence, and no observed player, uninvited threat, or ambiguous interleaving or shared reward. Unattributed gains stay local. Supported gains, including signed or zero values, map the concrete encounter's experience and level as historical measurements.

Active transferable review records and pending handoff can block dependent inference. The roster and optional room interpretation stay local. Generic score/combat or unassessed exit mappings can still leave transferable gaps. Text readers currently do not produce the full confirmed gear state/source or route area/wander assessments that advanced actions require. See [Evidence Handoff](EvidenceHandoff.md) and [KM Evidence](KmEvidence.md).

Run `python -m unittest tests.test_knowledge_gameplay tests.TestProvisions tests.TestTraining tests.TestWealth` for local dispatch, feedback, and freshness checks.
