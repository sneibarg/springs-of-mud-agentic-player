# Play

`AgentRuntime` runs gameplay on its worker while the operator mode is `play`. First play for a login initializes the engine through bootstrap or verifies the playing prompt and current command list against retained knowledge. Returning from idle reuses an eligible engine on the same binding. A new login or host lease requires fresh validation. Operator requests run at worker boundaries, after the current exchange returns. See [Agent Runtime](AgentRuntime.md), [Bootstrap](Bootstrap.md), and [Host Sessions](HostSession.md).

## One step

1. **Observe.** Drain queued prompt frames in order. `ObservationPipeline` retains raw lines and folds complete frames into live memory and semantic evidence. Pending actions and unfinished frames hold the next decision until a clean boundary.
2. **Decide.** Consult the rules below. The engine can wait or select one command.
3. **Act and fold.** Check authority and the applicable action guards. Record the pending action before sending, then fold the prompt-bounded reply before the next decision. Interruptions retain the partial reply and pending action for review or later completion. Checkpoint recovery archives the action without resending it.

A complete look with a room title and valid compact or verbose exit section refreshes present occupants, exits, and item sightings. Movement clears current location during the exchange. A confirmed directional reply can establish an observed destination and edge. A recognized refusal restores the origin, and uncertain movement calls for a fresh look. See [Working Memory](WorkingMemory.md) and [Feedback-driven Gameplay](FeedbackGameplay.md).

## Decision order

| Priority | Rule |
| --- | --- |
| 1. Danger | In combat, send available `flee` at or below the flee threshold (20 HP by default). Use labeled prompt HP when present and observed combat HP otherwise. |
| 2. Uninvited threat | Try a known untried exit from the current room, then available `flee`. |
| 3. Combat hold | While still fighting, wait and keep observing. The wait records a hold the next decision can read. A confirmed move clears the old fight before the destination's threats are applied. |
| 4. Room refresh | Send `look` when the room is unknown or needs refresh, if available and a prior unusable look has not blocked it. A required refresh can hold the step. |
| 5. Provisions | Handle hunger, thirst, or an explicit food/drink search. Verify carried stock or use observed sources and supported routes. |
| 6. Training | For an active request, check counts, find or travel to confirmed services, and select one practice or train command at a time. |
| 7. Exploration | Follow the selected explore mode or wait. While enabled, exploration takes precedence over explicit travel, gear, and level objectives. |
| 8. Explicit objectives | With a bound player, recover gear or travel to an observed room. Gear recovery asks for an initial score when needed. Unresolved objectives can hold the step. |
| 9. Level goal | Obtain an initial score when needed, consider a supported remembered-source investigation, then ask KM for the first executable attempt. When that hunt has no executable command and is not a deliberate wait, save if this level has no checkpoint yet, then send `recall`, then `where`. A blocked `kill` or `consider` continues to an untried exit, then that same leave. A room that has produced a kill, at a wait pace, keeps the exit untried and still uses the leave. A met goal stays a wait. That room also stays a wait when the pace is ahead, on, open, or sampling and the view names an untried exit. Combat, a repop wait, a hunt with nothing to send, a refused command with no fallback, and a met goal record hold, yield, blocked, or goal for the next decision. Without a goal, this branch waits. |

Every gameplay verb requires current server-observed availability. Level attempts and knowledge proposals also check refusal blocks, combat restrictions, and current target identity where applicable. Protected targets cannot be attacked. Provision and training proposals recheck their context before sending. See [Operator Control](OperatorControl.md) and [Provisions](Provisions.md).

## Exploration and progress

Cautious exploration scans directions individually. Steady uses one room-wide scan per visit. Both require a readable scan and avoid an untraveled direction when a named mobile there is already known to be aggressive. Bold takes the first known untried exit without scanning. The exploration review retains visited room IDs and a derived assertion list. KM writes use the separate journal handoff.

The optional `goal` setting supplies a target level, risk ceiling, and time budget. The checked-in YAML omits it. A score needs the level/hours line and experience-to-level line to update `PlayClock`. Vitals, position, and lesson counts update their respective state when present. The question derives elapsed minutes from the difference between observed score hours and the starting hours. Current nonplayer readings carry an outlook only from a fresh consider for that encounter. Players and protected encounters are left out. The question orders the rest safe, then even, then risky, then fatal, then a reading with no fresh outlook. The same group breaks by lowercase name. See [Configuration](Configuration.md).

**Death recovery takes precedence over the level deadline.** The server's personal death notice clears the old fight and room presence, resets the level notch to `cautious`, and starts a 30-step cooldown. A completed room listing after the notice can establish the respawn location. During recovery, level questions use a cautious ceiling and an open budget. A `kill` requires a fresh `safe` consider. The runtime counts completed gameplay steps, including waits, starting after the step that detected the death. Another death restarts the count. Scores still update progress, so the next level question after recovery uses the configured budget and latest observed elapsed time.

## KM decisions and maintenance

Startup ensures the configured KM player even when the runtime starts idle. Production queries use the retained player situation through som-nlp-service. KM defaults to the Ollama base URL and supports an override. Level questions create fresh goal and progress views, decode licensed attempts, and validate the resulting action lease. Typed route, aggression, gear, and source conclusions also undergo freshness and local checks. The baseline endpoint supports isolated level evaluation. See [Inference Requests](InferenceRequests.md) and [Knowledge View](KnowledgeView.md).

Pending handoff or unresolved transferable review can block dependent inference while authorized local safety and observation continue. Idle and periodic maintenance can publish evidence, export KM state, write checkpoints, and send a keepalive at a clean prompt when needed. Shutdown skips keepalive. Recovery replays eligible historical journals before new evidence and requires fresh tactical observations. See [Evidence Handoff](EvidenceHandoff.md) and [Runtime Persistence](RuntimePersistence.md).
