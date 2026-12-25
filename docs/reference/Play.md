# Play

On the `AgentRuntime` worker, while the control mode is `play` and the telnet session is connected, the drive thread repeats one observe-decide-act step. `idle` stops the steps and leaves the session connected. The engine does not send `quit`. A later `play` steps again and does not bootstrap again.

`AgentRuntime` processes operation requests at `PlayerControl.drive` boundaries. A play request restores command descriptions and verifies current availability, or runs `Bootstrapper`, before completing its future. `drive` also calls the idempotent `on_play` callback once on entering play. When `bootstrap.initial` already did that work, the engine from that login is kept and `on_play` does not load knowledge a second time. After `on_play`, `drive` calls `GameplayEngine.step` on that same thread. `bootstrap` still runs on that thread, and that iteration does not step. A step that has started finishes its exchange before the mode change is noticed.

`GameplayEngine.observe()` folds queued frames and pending outcomes without choosing a new gameplay action. The host-session adapter uses it before manual handoff and shutdown. A fresh command lease receives a new session wrapper and revalidates observations before resuming.

## One step

`step` does four things, then returns the command it sent, or an empty string when it waits.

1. **Observe.** `CommandChannel.drain` reads lines the server has already queued. It answers the same pager and replace-existing gates as `exchange`. A playing prompt is stored on `last_prompt` and left out of the text. Drain sends no gameplay command.
2. **Fold.** The shared ObservationPipeline records source text and immutable semantic evidence in the session journal while applying observations. A prompt-framed look with a room title and `Obvious exits:` replaces current occupants, exits, and raw object sightings. Historical sightings stay stored by ID. A score page that contains the level line, the hit line, and `You need N exp to level.` updates the play clock. `You are standing.` clears a fight. A line ending in `is here, fighting YOU!` marks a fight this character did not start.
3. **Decide.** The first matching rule below produces at most one command.
4. **Act.** `CommandChannel.exchange` sends that command. The reply is folded before the method returns, so the next step decides from it.

A wait sends nothing. The drive thread pauses `wait_s` after a step that sent nothing, then drains again. Lines that arrive during that pause are included in the next observe.

Disconnect, `PromptTimeout`, and the channel's auth and save failures stop the drive loop. The mode is left as the operator set it.

## What the step may send

Every gameplay verb must be in the latest server-observed `session.available_commands`, with `commands_observed` true. Knowledge and help supply descriptions only; unavailable names cannot be sent even if retained KM decisions still mention them. `quit`, `delete`, `murder`, `steal`, `password`, and `!` are not sent even when the list contains them.

The rules, in order:

Provision handling inserts a branch after safety/current-room refresh and before exploration or elective objectives. Hungry/thirsty play checks inventory first, then verified carried supplies or fresh KM sources, including without a level goal. An explicit `provisions food` or `provisions drink` request also enters this branch while healthy and completes on a confirmed carried supply, without consuming it solely to finish the search. Queued travel/gear/explore intent remains intact. See [Provisions](Provisions.md) for bounded identify probes, acquisition, guards, and completion feedback.

Training handling is the next branch, still before exploration and the level question. `training on` asks play to find the practitioner and the trainer and to spend practice sessions and training sessions. A stored room is approached with the learned route. A room is probed only when it has one eligible nonplayer and that role is still unknown. Bare `train` confirms a trainer. Bare `practice` only lists skills. `practice <skill>` confirms a practitioner. The first listed skill below 100 and the first listed train stat are spent, one command at a time. Danger, an uninvited threat, and look still outrank this branch. See [Operator Control](OperatorControl.md).

1. **Danger.** Session combat state says the character is fighting, the last playing prompt has hit points at or below 20, and `flee` is known. Send `flee`.
2. **Leave a threat.** A mobile is here fighting this character, and this step did not `kill` that mobile. Send an untried exit from the current room. If none is known, send `flee`. If neither is known, wait.
3. **Look.** This process has no current room, `look` is known, and an earlier look did not fail to name a room. Send `look`. A bootstrap that just finished already has the room, so this rule waits. A restore from knowledge looks once. A direction invalidates location while its exchange is in progress. A complete movement reply establishes the new provisional visit; a recognized refusal keeps the origin; an uncertain reply makes the next step look again. Only a confirmed directional reply establishes a forward map connection.
4. **Explore.** `explore` is off until the operator enables it. `explore on` and `explore cautious` select cautious. `explore steady` selects steady. `explore bold` selects bold. These are the same three notches as `som-notch` on `Som-Goal-View`. Cautious sends `scan <direction>` for the first untried exit that has not been scanned on this visit. The server looks up to three rooms along that direction. `You peer intently <direction>.` starts a readable reply. Steady sends bare `scan` once for the visit. `Looking around you see:` is that survey, and `nearby to the <direction>` names who is in the adjacent room. Someone `right here` does not name an exit. A direction is avoided only when a mobile named on that scan is already known to be aggressive and this character has not traveled that exit. An exit is traveled when this visit has taken it or its room record already has a destination. Any other being leaves the exit open. The next step takes the first untried exit left open. A reply that cannot be read is not taken and is not scanned again this visit. Without `scan`, cautious and steady wait. Bold does not send `scan`. It takes the first untried known exit. Explore does not continue into the level question.
5. **No goal.** `resources/agent.yml` has no `goal` section. Wait. The loop still drains.
6. **Score.** The clock has not folded a score, `score` is known, and an earlier score page did not contain the three lines above. Send `score`.
7. **Learned objectives.** The [feedback consumers](FeedbackGameplay.md) can execute one supported known-route, investigation, or gear step. Explicit local travel/recovery objectives wait when evidence is missing; without one, remembered experience sources can be investigated after local survey. Replies replace evidence before another decision.
8. **Level question.** Ask Knowledge Machine, then send the first licensed attempt whose verb is known. While the character is fighting, `kill`, a direction, and `recall` are not sent. The library does not yet identify the opponent, so those hunt results wait instead of starting another attack or leaving the room by a hunt rule.

`goal` is optional:

```yaml
goal:
  kind: level
  level: 5
  risk: cautious
  minutes: 0
```

`kind` must be `level`. `level` is an integer of 1 or more. `risk` is `cautious`, `steady`, or `bold`, and it defaults to `steady`. `minutes` of 0, the default, is an open budget. A present section without `level` raises `ValueError`. Without the section, no level question is asked.

The play clock lives on `WorkingMemory.session.progress` for this process. `memory.PlayClock` maintains progress, while `WorkingMemory.session.combat` owns vitals, position, and fight markers. It keeps the level, the experience still to level, the span from the first score on that level, the hours from the score line, the notch, the cooldown, the save count, and the steps since the last score. The operator memory review includes it under `session`. KM-era runtime checkpoints preserve it historically; the pre-KM memory/knowledge stores have been removed. Elapsed minutes are the difference in score-page hours times 60. A fraction inside the level is not parsed. The span is 0 until the first score on that level.

The engine keeps room/exit freshness, unusable-reply markers, and the latest prompt on the same memory-owned session. Recreating the engine preserves them. A pending action is recorded before exchange and cleared after its reply is folded. Interrupted actions remain visible and are not automatically resent; runtime checkpoints archive them on recovery. `play.MemoryObservation` parses score and fighting-you text, and domain state objects apply the resulting observations.

A consider is fresh only after this visit's `consider` reply estimated the identified current encounter. Freshness is keyed by encounter ID and is invalidated by disappearance, changed auras, fighting, or a new visit. Duplicate ambiguous target names cannot license an attack or consider command. A stale consider is given to the question with no outlook, so the library surveys it again. Players and historical sightings are not put on that list. Consider replies are linked to the pending action's encounter ID rather than filed as fresh evidence for every matching name. A notch stored from an earlier question is clamped to the current `goal.risk` before the question is built.

`som-flee-floor` on the question is 20. That is the same threshold as the danger rule.

A complete room visited while explore is on is appended to `session.explore.room_ids`. `session.explore.assertions` is then rebuilt as KM `now-has` expressions: one `Som-Room-Exit` for each active exit, one `Som-Explored-Room` for the place, and one `som-explored-room` sequence on the player situation. The player name is the KM situation name. Each expression is the body accepted by `POST /km/players/{player}/assertions`. The step stores that list and does not post it. The evidence handoff still submits the journal's own mapping of the same look.

## Knowledge Machine

KM is reached through som-nlp-service, the same origin as `ollama.base_url`. `KmClient` is the bridge.

| Method | Route | What it does |
| --- | --- | --- |
| `query` | `POST /km/query` | One expression. A successful result stays on the service session. |
| `assert_expression` | `POST /km/assertions` | One expression. A successful fact stays on the service session. |
| `baseline` | `POST /km/baseline` | One question, a list of expressions. The service starts from the library it loaded at startup and drops the derived frames. |
| `query_player` | `POST /km/players/{player}/query` | Query one retained player situation. |
| `assert_player` | `POST /km/players/{player}/assertions` | Assert into one retained player situation. |

Every `AgentRuntime.start()` (including the CLI `run_agent` adapter) checks the agent's KM situation before loading saved connections, opening the control listener, or logging into the game. This also runs when the agent starts idle, with no goal or initial game bootstrap. Listing agents does not call KM.

`KmPlayer` names the instance `Player-{accountName}-{characterName}`, preserving case; for example, `Player-sneibarg-Janky`. Within either component, each UTF-8 byte other than an ASCII letter or digit is encoded as `_xx` in lowercase hexadecimal. This keeps names valid for the player routes and prevents different account/character pairs from sharing a situation.

Startup queries `(in-situation *Global (the instance-of of *Player-sneibarg-Janky))`. An existing `Som-Agentic-Player` is reused. A missing instance (`nil` or `()`) or KM's generic first-reference `(Thing)` placeholder is asserted as `Som-Agentic-Player` in `*Global`, then queried again to confirm creation. Whitespace inside the singleton Thing list is accepted; a list with any other type remains incompatible. The assertion specializes the placeholder without clearing its facts. A failed request, failed reasoning result, incompatible existing instance, or unconfirmed creation stops startup with exit status 1. No situation is cleared or replaced. `KmPlayer.query` and `assert_expression` use the player routes so later expressions can access that situation's retained assertions. Production level questions use these retained player routes after synchronization; baseline remains an isolated-question facility.

Assertions survive agent runtime restarts while the same NLP service process is running. The service currently stores player situations in memory and loses runtime assertions on its own restart. Startup recreates a missing player, and authenticated journal replay restores supported evidence from runtime checkpoints. Durable service persistence is a companion-service gap.

The body for `baseline` is `{"expressions": ["...", "..."]}`. A successful body is `{"ok": true, "results": [...]}`. Each result has `answer` in KM's printed syntax. An empty answer is `nil`. A blank expression is not sent. HTTP 400 and 501 raise `KmError` with the service's `error` string.

The level question copies the caller-owned goal/clock/combat inputs and allocates unique goal, progress, view, and reading frame identities through InferenceRequest. The last four expressions read `som-notch`, `som-cooldown-next`, `som-licensed-rule`, and `som-attempts` of the licensed directive. An attempt is `(:args role category verb argument)`. Several attempts are one `:seq`. The first executable verb is the command. A hold, rule 1, rule 14, or a stale clock has no attempts, and the step waits.

`km.base_url` overrides the origin. It defaults to `ollama.base_url`. The paths default to `/km/query`, `/km/assertions`, and `/km/baseline`. `resources/agent.yml` does not need a `km` section.

`km.players_path` overrides `/km/players` for the player-scoped methods.

The unscoped `/km/query` and `/km/assertions` routes are not used for production decisions. The step uses player-scoped routes with fresh request frames, checked session/input context, and synchronized knowledge. A bound or handoff-backed session cannot fall back to baseline.

## What this iteration does not do

- It does not greet, reply, follow, or group.
- It does not practice, wear, or cast.
- It does not send `who`.
- It does not save memory or knowledge on each step. The process still saves memory when it exits.
- It does not treat a death as a KM `death` event. A score that says `You are standing.` clears the fight flag. A confirmed flee also clears it; a refusal does not.
- It does not path to a room. An exit is one untried direction from the current look.
- A server refusal of a known command can be chosen again on a later step, except a look or a score that produced no usable page, which is not sent again this process.
- `bootstrap.defer` is unchanged. The step does not call Ollama.

Room observations, item enrichment, and directed movement identity rules are documented in [Working Memory](WorkingMemory.md). This iteration records observed map edges but does not query or execute KM routes.

On a restored login, `CommandAvailability.restore_commands` consumes the login prompt, sends `commands` once, and reuses that synchronized channel for the engine. It does not repeat every help request. Verification failure leaves availability unknown. Only explicit checkpoint command descriptions can skip help bootstrap; observed verbs may use matching help. Model/category updates cannot expand the list.

Bootstrap and restored-login verification use the same ObservationPipeline as gameplay. Complete gameplay looks also refresh the local WorldKnowledge snapshot, while current occupants remain memory-owned. Interrupted exchanges retain partial raw evidence and the pending action without applying an incomplete page. EvidenceHandoff now submits bounded plans before dependent inference and on the periodic/idle/shutdown lifecycle. Pending, partial, unsupported, or failed work blocks the KM-dependent question while local authorized safety/observation actions remain available. Fresh request identities, result context checks, and command-boundary leases are implemented in [Inference Requests](InferenceRequests.md). See [Evidence to Knowledge Machine](KmEvidence.md).

Production SessionBinding guards the actual authenticated account, character, connection, and memory before actions and player KM calls, and after calls/results return. Reconnection archives the old live session and starts fresh current state. The [handoff coordinator](EvidenceHandoff.md) preserves receipts across engine recreation on the same session. Idle maintenance runs on the drive thread and issues no gameplay commands.

InferenceCoordinator validates context around every retained call and before decision feedback. GameplayEngine checks the accepted-input lease once more before dispatch. Changed observations/configuration, superseded results, failed evaluations, and incomplete batches cannot issue a command through this path. Route/aggression/regear builders use fresh roots; the feedback consumers validate their typed conclusions before sending one supported action.

The engine binds WorldKnowledge to its session/player/handoff context for [typed knowledge queries](KnowledgeView.md). Those query operations do not execute route/mobile/gear actions yet. Level answers now pass through KmReader, including nested/escaped attempt arguments, before the existing command and freshness guards.

## Checkpoints and export

The drive thread checkpoints pending gameplay actions before sending, source/semantic observations on receipt, and outcomes afterward. Interrupted commands remain archived on restart and are never automatically resent. Idle/shutdown and periodic maintenance separately export the scoped KM player and checkpoint local receipts. Recovery starts with a fresh tactical session and processes authenticated historical evidence before new KM questions. Unsupported historical records still block synchronization. See [Runtime Persistence](RuntimePersistence.md).

## Prompt-bounded observation

A gameplay tick first closes and evaluates every queued prompt frame in order, using each frame's own prompt. All unfinished text waits for its closing prompt, including asynchronous speech or rewards. No new action is selected while that input or an interrupted action remains pending. A later prompt can complete a timed-out action without resending it. Events that invalidate room presence or numbered item positions require a successful fresh look before normal play resumes; existing local combat escape handling still takes priority once the frame is complete. See [Working Memory](WorkingMemory.md#prompt-frames-and-asynchronous-events) for classification, ordering, unknown-text retention, and KM mapping limits.
