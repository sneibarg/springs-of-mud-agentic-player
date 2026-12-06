# Play packages

Status: implemented. The modules now live in the packages below. This document records the split. The [architecture map](../reference/Architecture.md) matches the tree.

`play` is one flat package of 57 modules. It currently owns the gameplay step, the telnet exchange, server-text parsing, first-login learning, the local knowledge cache, KM question text, evidence handoff, and recovery checkpoints. Those are separate reasons to change. A parser for `scan` and the writer of a checkpoint file do not belong in the same package as the step that sends one command.

The [Goal](Goal.md) and [Strategy](Strategy.md) proposals still name future `goal` and `strategy` packages. This split does not create them. `LevelGoal` stays with the KM question that reads it.

## Packages

| Package | Owns | Leaves alone |
| --- | --- | --- |
| `play` | One observe-decide-act step | Parsing, KM text, checkpoints |
| `channel` | One game exchange and its failures | What the reply means |
| `observe` | Server text turned into session records | Which command comes next |
| `bootstrap` | The first-login lesson | Later play steps |
| `knowledge` | The local cache and one KM question at a time | Sockets and the journal |
| `km` | Expression encoding and printed answers | Which fact is asserted |
| `evidence` | Journal rows turned into accepted KM facts | When the drive thread saves |
| `session` | Login binding, checkpoints, and the KM export | The gameplay decision |

`memory`, `net`, `prompt`, `runtime`, `control`, `agent`, and `util` stay where they are. `memory` continues to import none of these packages. `net` continues to own sockets. `KmClient` stays in `net/rest`. `runtime` remains the composition root: `RuntimeSession` is allowed to construct every package.

## Dependency direction

```
runtime → play, bootstrap, knowledge, evidence, session, channel
play → observe, knowledge, evidence, channel
bootstrap → observe, knowledge, channel, prompt
observe → channel, knowledge, memory
knowledge → km, memory
evidence → km, memory, bootstrap
session → channel, knowledge, memory, net
channel → net.telnet
km → stdlib
```

`evidence` may call `BootstrapCompletion.publish`. That is the one edge from evidence back to bootstrap. Bootstrap does not import evidence.

`observe` may import the server-shaped records on `WorldKnowledge` (`HelpTopic`, `AreaRecord`, `PlayerRecord`, `BeingRecord`, `RoomSnapshot`, and their companions). Those records stay in `WorldKnowledge.py` for this move. `knowledge` does not import `observe`.

## play

The step. Four modules:

| Module | Responsibility |
| --- | --- |
| `GameplayEngine` | Drain, choose one command, send it, record the reply |
| `KnowledgeGameplay` | Turn one fresh conclusion into one supported action |
| `GameplayProposal` | The action `KnowledgeGameplay` returns |
| `CommandAvailability` | Confirm the live command list before play trusts it |

Explore policy stays on `GameplayEngine`. `ExploreState` stays in `memory`. The engine reads a `ScanReading` from `observe` and asks `evidence` for explored-room expressions. It does not parse scan lines or assemble KM syntax itself.

## channel

The exchange used by the step, bootstrap, and the readers that send `help`, `look`, `who`, and `areas`.

| Module | Responsibility |
| --- | --- |
| `CommandChannel` | Send one line and collect server text through the playing prompt. `PromptFrame` stays in this file |
| `PlayError` | `PromptTimeout`, `AuthenticationRejected`, `CharacterSavePending`, `SessionDeclined` |

`CommandChannel` keeps using `net.telnet.PromptProtocol`. It does not move into `net`, because the failure types and the exchange belong to the player loop rather than the socket.

## observe

Pure readings and the pipeline that applies one server reply to working memory and the evidence journal.

| Module | Responsibility |
| --- | --- |
| `ObservationPipeline` | Feed one reply into memory and evidence |
| `WorldReader` | `look`, `who`, and `areas` text. `parse_room`, `parse_who`, and `parse_areas` stay here |
| `HelpReader` | Help pages. `parse_help` and `parse_command_names` stay here |
| `ScanReading` | A directional peer and a bare room survey |
| `MemoryObservation` | Score lines and fighting-you lines applied to the session |
| `GameEventObservation` | Room events that arrive outside a commanded look |
| `OutcomeObservation` | Success and refusal of a command just sent |

`WorldReader.read_areas` and `HelpReader.read` still accept a `CommandChannel`. The send and the parse stay in one file. A later split of "send help" from "parse help" is a separate change.

## bootstrap

The drive-thread lesson that runs before ordinary play.

| Module | Responsibility |
| --- | --- |
| `Bootstrapper` | Walk the login commands and record what comes back |
| `BootstrapCompletion` | Publish `som-bootstrap` after the collected evidence is accepted |
| `CommandCategorizer` | Ask the model for a help category |
| `CommandLesson` | One command-list completion |
| `CategoryLesson` | One category completion |
| `HelpLesson` | One help-page completion |

## knowledge

The local picture of the world and the questions asked about it. These 22 modules change together when a KM view gains or loses a slot.

| Module | Responsibility |
| --- | --- |
| `WorldKnowledge` | Login snapshot plus revision-checked conclusions. Record dataclasses stay in this file |
| `KnowledgeQueries` | Run one bound question and cache the typed result |
| `KnowledgeQuestions` | Choose the question builder for a kind |
| `KnowledgeDecoders` | Turn printed answers into the result objects below |
| `KnowledgeResult` | Status, value, revision, and request identity |
| `InferenceCoordinator` | Freshness of a retained call |
| `InferenceResult` | One coordinator outcome |
| `PreparedQuestion` | Expressions ready to send |
| `LevelGoal`, `LevelQuestion`, `LevelAttempt` | Level view, its readings, and one licensed attempt. `MobileReading`, `LevelDecision`, and `clamp_notch` stay with `LevelQuestion` |
| `AggressionQuestion`, `AggressionAssessment` | Route aggression |
| `RouteQuestion`, `RoutePlan`, `RouteStep` | A path |
| `RegearQuestion`, `GearRecovery`, `GearStep` | Gear recovery |
| `AreaChoice` | Area selection |
| `MobileDestination` | A remembered mobile's room |
| `CommandFact` | A command conclusion |

`WorldKnowledge.bind_queries` continues to construct `KnowledgeQueries` lazily. A `knowledge.questions` subpackage is not part of this move. The cache and the questions are one contract.

## km

The language boundary. No gameplay policy.

| Module | Responsibility |
| --- | --- |
| `KmSyntax` | Frames, tokens, sequences, `now-has`, and answer unwrapping |
| `KmReader` | Printed KM values as data. `KmSymbol` stays in this file |

## evidence

What the journal is allowed to become inside the player situation.

| Module | Responsibility |
| --- | --- |
| `EvidenceHandoff` | Submit pending evidence and stop on the batch limit. `HandoffResult` stays in this file |
| `RecoveryHandoff` | Drain an older matching prefix before live evidence |
| `HandoffPolicy` | Batch size and retry limits |
| `EvidenceMapping` | One journal row's KM shape |
| `EvidenceProjection` | The projection of commands and related rows |
| `KmEvidenceAdapter` | Mapping plus projection rendered as expressions |
| `KmGearEvidence` | Gear expressions. A display sighting stays short of ownership |
| `CommandSituation` | Available commands as situation expressions |
| `RoomAssertion` | Explored rooms as situation expressions. The step stores them and does not post them |

## session

State the worker keeps across steps. The gameplay step does not import this package. `RuntimeSession` does.

| Module | Responsibility |
| --- | --- |
| `SessionBinding` | The authenticated account, character, and connection required before a player KM call |
| `RuntimeCheckpoint` | The document written for recovery |
| `CheckpointStore` | Atomic files for that document |
| `RuntimePersistence` | When the drive thread writes. A storage error stays a `PlayError` and authorizes no further action |
| `KmPersistence` | Export through the existing KM save endpoint |

## Public imports

`play/__init__.py` exports `GameplayEngine` only. `Bootstrapper` exports from `bootstrap`. `WorldKnowledge` exports from `knowledge`.

Call sites today import concrete modules (`som_agentic_player.play.ScanReading`). The move updates those imports in the same change. `play` does not re-export the modules that left, so the old package does not remain a second path to everything.

`from som_agentic_player.play import KmReader`, `KnowledgeDecoders`, and `KnowledgeQuestions` become imports from `km` and `knowledge`.

## Migration

Move files and rewrite imports in one change. Behavior, checkpoint documents, KM expressions, and operator commands stay as they are.

Order inside that change:

1. `km`, then `channel`.
2. `knowledge`, then `observe`.
3. `bootstrap`, then `evidence`, then `session`.
4. Slim `play` and point `RuntimeSession` at the new modules.
5. Update tests to the new import paths. Test module names can stay.

A class or dataclass that already has functions keeps its own PascalCase file. Field-only records that already share `WorldKnowledge.py`, `CommandChannel.py`, `LevelQuestion.py`, `WorldReader.py`, `EvidenceHandoff.py`, and `KmReader.py` stay in those files.

## Verification

Compile the moved modules. Run the existing unittest modules that import them, including bootstrap, the gameplay engine, explore, knowledge view, evidence handoff, command availability, and package imports. Do not run the live suite. Update `docs/reference/Architecture.md` in the same change so the package list matches the tree.
