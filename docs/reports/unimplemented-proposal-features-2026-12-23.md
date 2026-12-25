# Unimplemented proposal features

Date: 2026-12-23

## Assessment

Ten proposals live in `docs/proposals`. The package split and the memory integration contract are in the runtime. The level goal is loaded from config, a session clock records scores, and `GameplayEngine` asks the Knowledge Machine for one licensed hunt command. The social loop, personality, practice spending, the gear strategy, Bayesian social ranking, and Belief documents are absent.

This report lists features those proposals specify that the player does not do. Each proposal's own "gaps this proposal leaves in place" stay out of scope. Those sections already say the character does not walk to a person or a guild, does not answer channels, and does not buy from shops.

The comparison is a reading of `src/som_agentic_player` and the proposal texts on this date. The unittest suite was not re-run. Companion repositories were read only to confirm that `som-nlp-service` still exposes `POST /bayes/inferences` and that `som-server-modulith` still has no `BeliefDocument`.

## Summary

| Proposal | Present in the player | Unimplemented |
| --- | --- | --- |
| [Play packages](../proposals/PlayPackages.md) | The named packages and the dependency split | None of that split |
| [Memory](../proposals/Memory.md) | Session identity, journal, handoff, fresh KM questions, checkpoints, feedback play | Evidence mappings and service reload listed below |
| [GameplayEngine](../proposals/GameplayEngine.md) | One step, drain, danger flee, leave an uninvited threat, look, explore, one KM command | Bonds, speech, company, cadences, voice |
| [Goal](../proposals/Goal.md) | `LevelGoal` config and `PlayClock` score fields, sent into a KM view | Local pace, death notch, gate, and the `src/goal` package |
| [Strategy](../proposals/Strategy.md) | KM returns a licensed attempt; the engine sends the first accepted command | Python catalog and `LevelStrategy`; several view inputs are never sent |
| [Personality](../proposals/Personality.md) | — | The disposition, its config, and its sequence hook |
| [Practice](../proposals/Practice.md) | — | Listings, guild marks, and `PracticeStrategy` |
| [Gear](../proposals/Gear.md) | An explicit recovery objective can wear, get, or buy one confirmed piece | Autonomous replace, enchant, ask, and `gear_gate` |
| [Bayesian social](../proposals/BayesianSocial.md) | Room speech is stored as a `Conversation` | Bond predicates, the ranker, and company updates |
| [Beliefs](../proposals/Beliefs.md) | Assertible KM facts the proposal names as inputs | Belief documents, evidence links, and revision |

## Play packages

`docs/proposals/PlayPackages.md` says the split is implemented. The tree matches that claim. `play` holds the step (`GameplayEngine`, `KnowledgeGameplay`, `GameplayProposal`, `CommandAvailability`). `channel`, `observe`, `bootstrap`, `knowledge`, `km`, `evidence`, and `session` exist. `memory` imports none of them. `play/__init__.py` exports `GameplayEngine` only.

Later work added modules the proposal does not name: `ProvisionGameplay`, wealth and provision readers, `HealerReader`, `text`, and session keepalive. `bootstrap` imports `session.SessionKeepalive`, which the proposal's dependency diagram does not draw. Those are additions. They are not missing pieces of the split.

## Memory

The proposal header still says step 1 is documentation only. The [2026-11-27 refactor report](working-memory-world-knowledge-refactor-2026-11-27.md) marks steps 2 through 12 complete, and the current modules match that report: `SessionIdentity`, `EvidenceJournal`, `EvidenceHandoff`, `InferenceCoordinator`, `WorldKnowledge`, `KnowledgeGameplay`, `CheckpointStore`, and `KmPersistence`. Pre-KM memory and knowledge snapshot clients are gone, which is the later user decision recorded in that report. The proposal's legacy-migration scenarios were retired with them.

These contract limits are still open. `docs/reference/KmEvidence.md` and `docs/reference/FeedbackGameplay.md` describe the same limits in the running code.

- Utterance, social, exchange, combat, arrival, departure, environment, and unclassified events have no KM mapping. `KmEvidenceAdapter` keeps those records unsupported.
- The `who` roster has no roster index and stays in review.
- A score, and generic combat or progress on an observation, are not published as historical mobile facts.
- Ordinary server text does not produce confirmed gear-state ids, gear-source ids, room-area assessments, or wander assessments. Callers must supply those contracts. The adapter will not invent them.
- Loot and defeat-loot remain conclusions only. The engine does not send them.
- `som-nlp-service` can export a player and does not reload that export on restart. There is no service epoch. `docs/reference/Architecture.md` still records that companion gap. Local checkpoints and ordered replay of supported observations are the recovery the player has.

## Gameplay engine

`GameplayEngine.step` drains, chooses one command, and folds the reply. `flee_hp` defaults to 20. Fighting at or below that hit count sends `flee` when the verb is known. An uninvited threat leaves by an untried exit, then `flee`. A room that is not current sends `look`. Explore mode scans and takes untried exits. With a level goal, the engine builds a `LevelQuestion` and sends the first licensed attempt that command availability accepts. `quit`, `delete`, `murder`, `steal`, `password`, and `!` are refused. Provisions and an explicit travel or gear-recovery objective run before that question.

The proposal's later phases are absent.

- There is no `PlayObserver`, `SocialConnection`, or engine `Situation`. `WorkingMemory` has no `remember_connection`, `connection_for`, or `connections`.
- The step does not greet, answer a tell, or answer a say that names the character. `Conversation` can store a topic. Nothing in the step reads it as a pending reply.
- The step does not send `who` on a cadence, and it does not greet agentic characters first.
- `AgentConfig` has `bootstrap.defer`. It has no `play.defer`, `social_every`, `who_every`, or `save_every`. Speech prompts are not requested from the step.
- Standing up is recorded if `stand` was sent. The priority list does not send `stand` before speech, because speech is not sent.
- Company is absent: no `follow`, no `group`, no `grouped` standing, no `gtell`.
- The proposal's phase tests for a queued tell, one greeting, voice completion, and company success are not in `tests/test_gameplay_engine.py`. That module covers the KM step that exists.

## Goal

`AgentConfig` loads an optional `goal` section into `LevelGoal`: kind `level`, target level, risk ceiling `cautious` / `steady` / `bold`, and a minute budget. `PlayClock` stores start level, level, experience to level, experience span, hours, score count, prior notch, cooldown steps, saves, and score steps. A score page updates the clock through `PlaySession.note_score`. Each play step increments `score_steps` after the first score. `LevelQuestion` publishes those fields as a `Som-Goal-View` and a `Som-Progress-Projection`. A successful answer writes the returned notch, clamped to the ceiling, and the returned cooldown back onto the clock. A sent `save` increments `saves`.

The Python package in the proposal is absent. There is no `src/goal`, no `Goal`, `Progress`, or `GoalView`, and no `tests/test_goal.py`.

The clock analysis the proposal keeps in that package is also absent from the player:

- Pace words `sampling`, `open`, `behind`, `ahead`, and `on` are not computed here. Start fraction is always sent as `0`. Elapsed minutes are `(hours - start_hours) * 60` after the first score.
- `met`, `deadline_missed`, `deaths`, `started_at`, `hungry`, and `thirsty` are not fields of the clock. Hunger and thirst are provision state, used by `ProvisionGameplay`.
- `note_death` does not exist. A player-death line can set the position word to `dead`. It does not drop the notch or set `cooldown_steps` to 30. Cooldown changes only when a level question returns `som-cooldown-next`.
- `You receive N experience points.` does not reduce `exp_to_level`. The next score replaces it. The line is used to attribute a mobile's yield.
- `goal.score_every` is not loaded. The engine asks for `score` when `score_count` is 0. It does not ask again because fifteen steps passed or a fight ended.
- `gear_gate` is not a view field.
- A changed target does not reset the clock. `PlayClock.note_score` keeps the original start level for the session.

Any pace, notch, or licensed-rule arithmetic beyond the fields above lives in the KM component the question queries. This repository does not contain that arithmetic.

## Strategy

There is no `src/strategy`, no `Strategy`, `LevelStrategy`, `CommandCatalog`, or `Directive`, and no `tests/test_strategy.py` or `tests/test_level_strategy.py`.

`LevelAttempt` is the command shape the engine accepts from KM: role, category, verb, and argument. `GameplayEngine._licensed_command` sends the first attempt whose verb is known, not refused, and not blocked for this room. Fighting suppresses travel, `kill`, and `recall`. `kill` and `consider` require a current mobile or NPC.

The question never receives several inputs the proposal's rules require, so those rules cannot be applied from this player even when the KM library contains them:

- `gear_gate`
- `repop_room`
- a local `met` flag
- a local `score_due` or `checkpoint_due` flag (`score_steps` and `saves` are sent; the player does not turn them into those decisions)
- command-category headings and the SUMMARY fallback (`CommandCatalog.pick`)

`practice`, `train`, `follow`, `cast`, and `wimpy` are not selected by Python. They are sent only when a KM attempt names them and the verb is available. The proposal's rule that the level algorithm omits them is therefore not enforced in this repository.

## Personality

Nothing in `src` or `resources/agent.yml` implements this proposal. There is no `src/personality`, no `Personality`, no `Disposition`, and no `tests/test_personality.py`.

Unimplemented, in the proposal's own phases:

- Config for `hunter`, `traveler`, and `companion`, and for a mix of `bearing`, `company`, and `manner`, including the validation errors the proposal names.
- `Disposition.interrupt`, `act`, and `reply`.
- `SequenceStrategy.on_yield`, and the three openings (sociable wait, civil opening after the level child yields, idle opening after the last child yields).
- Manner lines: spare `nod`, plain `say`, and warm greet or reply text. No greet or reply prompt is filled from the step. `play.defer` is not a speech switch because that setting does not exist.
- Bond field `company` with values empty, `following`, and `refused`, and the observer updates for `nod`, follow success, and follow refusal.
- The composition root does not wrap a level strategy when a personality section is present. `AgentConfig` does not read a `personality` section.

## Practice

Nothing in the player stores a practice percent or chooses `practice` or `gain`. `WealthReading` treats `practice` as one of many verbs that can change coins. That is not a practice session.

Unimplemented, in the proposal's own phases:

- `LearnedAbility`, `PracticeState`, `PracticeCatalog`, and `PracticeStrategy`.
- The bare `practice` listing parser, the 18-column percent columns, and the eight weapon rows shared with gear.
- Score lines for class, practices left, and training sessions. `ScoreReading` stores level, hours, experience to level, hit, max hit, and position.
- Replies: `You practice <name>.`, learned, already learned, better-at, can't practice that, no sessions left, and `You can't do that here.` as a room mark.
- Gain listings, offers, `group_only`, train cost, and the standing check before `gain`.
- Config `practice.style` of `optimal`, `preference`, or `off`, and `practice.names`.
- Sequence order level, then practice, then gear.
- `tests/test_practice_catalog.py` and `tests/test_practice_strategy.py`.

## Gear

The proposal's strategy is absent. There is no `GearPiece`, `WeaponSkill`, `GearCatalog`, `GearStrategy`, `SequenceStrategy`, or `GearProgress`, and no `tests/test_gear_catalog.py` or `tests/test_gear_strategy.py`. `goal.kind` accepts only `level`, so `goal.kind: gear` and a `goals` list are rejected.

These proposal behaviors are unimplemented:

- Equipment, inventory, compare, look, identify, wield-band, object-level, alignment, and zap parsers that fill a piece list on working memory.
- Replace rules: wield or wear a better piece, join weapon skill, object level, and alignment, and publish `gear_gate` so a met level goal keeps hunting.
- Ask one player, once per slot, what they are wearing. Store the claim separately from our own compare.
- Enchant a spare at `steady`, or a worn piece at `bold` after `remove`, with `cast enchant weapon` or `cast enchant armor`.
- Ground `get` once weight and `get` replies are pinned. The proposal leaves this to its last phase. It is still unbuilt.
- `LevelStrategy` reading `gear_gate`. The level question has no such slot.

A different gear path is already in the runtime, and it is not this strategy. `engine.recover_gear(item_ids, reserve)` sets an explicit objective. `KnowledgeGameplay` may then send one `wear`, numbered `get`, or `buy` when a fresh KM recovery conclusion and a confirmed server snapshot agree. Loot stays unsent. `KmGearEvidence` can encode a confirmed gear state, including comparison, weapon type, wield band, and alignment, when a caller supplies that payload. Ordinary text still does not produce those ids. The autonomous replace and enchant goals in `docs/proposals/Gear.md` do not run.

## Bayesian social decisions

The proposal ranks one legal social act from bond assertions. The player has no ranker, no `Som-Social-Connection` frame, and no slots `som-standing`, `som-turns`, `som-bond-company`, `som-bond-name`, or `som-last-utterance`.

Unimplemented:

- The monotone order: agentic characters first, then more turns, then `noticed` before `unknown`, then lowercase name. Equal evidence keeps the name order. There is no probability cutoff.
- Filters that drop `avoid`, NPCs, and mobiles, and that limit follow and group to the bands the personality proposal already opened.
- Observer updates for seen, greet, answer, second greet, follow success, follow refusal, group success, stop following, and a fight against us.
- A missed send leaves standing and company unchanged. That rule has no bond to apply to.
- The rank note in the log, absent from the saved bond.
- The phase tests in the proposal. `play.defer` true sending no model request is moot: the ranker is not constructed, and the setting is not loaded.

`Conversation` records a channel, a tell, or a room topic and an interest integer. The step does not turn that record into a reply, a greeting, a follow, or a group. Incoming social lines can be classified by `SocialMessages` and `GameEventObservation`. They are not bond evidence, and the proposal itself leaves them unparsed until some other observer asserts a predicate.

## Beliefs

`docs/proposals/Beliefs.md` is a design for documents the player does not store and the Bayesian service does not write back. Confirmed on this date: the player source has no Belief type and no bayes client; `som-server-modulith` has no `BeliefDocument`; `som-nlp-service` still computes `POST /bayes/inferences` and retains nothing. The service `getBeliefs` method is the Jayes marginal read. It is not a SOMDB collection.

The whole proposal is unimplemented:

- Collection `Beliefs` and `resources/collections/SOMDB.Beliefs.json`, with one document per character, type, and subject. `characterId` is the foreign key. Document types are `player-cooperation`, `player-follow`, `player-group`, and `area-safety`, each with the network template, `queries`, `model`, and subject id the proposal names.
- Evidence links from an acknowledged KM fact (`observationId`, frame, slot, value, node, state), at most one link per node, replaced when the same slot is asserted again.
- Revision after a mapped `EvidenceHandoff` acknowledgement. The bayes module would run the stored network as one case, write `algorithm` and `marginals` on success, and write nothing on timeout, 400, 422, 503, or 500.
- Use of a cooperation marginal to order an already-open social band, and use of an area-safety marginal to withhold an area. The player never reads a stored marginal. `som-optimal-area` and route danger are unchanged because no belief consults them.
- `CharacterDeletedEvent` removing every Belief for that character. The player is specified not to open Mongo. That deletion belongs to the modulith, which has no Belief type.

The inputs the proposal says are already assertible remain the inputs. Mapped facts include area names and level ranges, explored rooms, beings, a fresh consider outlook, a confirmed gear state, and experience yielded by an observed mobile. Bond slots are not asserted, so a cooperation belief could not be revised even after the documents exist. Score text, the five character attributes, armor class, and combat outcomes (held, fled, died) are still not assertible, so `area-safety` still has no stats parent and no observed safety state. The proposal already states those limits. They remain true in `KmEvidenceAdapter`.
