# Architecture Map

This runtime plays an autonomous Springs of MUD character. som-server-modulith serves agent identity/persona and prompts; som-nlp-service provides model completions and the account/character's retained KM situation.

## Entry points

Packages live under `src/som_agentic_player`. Installed commands are `som-agentic-player` and `som-agentic-control`; module entry points are `som_agentic_player` and `som_agentic_player.cli`. `src/main.py` and `src/cli` are checkout-only launchers. Configuration and credentials remain external.

Public runtime, configuration, authentication, and host-session contracts are documented in [Agent Runtime](AgentRuntime.md), [Configuration](Configuration.md), and [Host Sessions](HostSession.md).

## Package ownership

Paths below are relative to `src/som_agentic_player`.

| Package/module | Responsibility |
| --- | --- |
| `agent` | Agent documents, registry, fixture loading, and shared YAML/mapping/Python configuration validation. |
| `runtime` | Single-use worker, correlated operation futures, frozen results/events/status, and `RuntimeSession` dependency assembly and cleanup. |
| `main` | Standalone startup, logging, console rendering, and optional operator-listener lifecycle. |
| `control` | Operator mode and request handling, output filtering, memory/world-knowledge/evidence review, and `RuntimeOperationError`. |
| `net` | `AccountSession` coordinates authentication sources, character selection, and game-session replacement. |
| `net/rest` | Agent/prompt retrieval, authentication, saved connections, Ollama completions, and KM query/assert/export clients. |
| `net/telnet` | Game socket/logon and HostSession transport with private agent input, command leases, and the human transcript. |
| `net/local`, `cli` | Operator control listener/worker adapter and its socket client. |
| `channel` | CommandChannel exchanges through a playing prompt, including paging, connection gates, and failures. |
| `text` | Shared output regex rules and named-capture matching used by transport, bootstrap, memory, and observation readers. |
| `observe` | Server-text readers and ObservationPipeline updates to live memory and immutable evidence, including provisions, training, and wealth. |
| `memory` | WorkingMemory, PlaySession, IDs, journals/review queues, and live state: rooms, combat, intent, provision sources/stock, training, and wealth coins/gemstones/assessed surplus gear. |
| `bootstrap` | Full and selective lessons, model enrichment, and completion-marker publication after required evidence is accepted. |
| `play` | Observe-decide-act steps, provision/training choices, and `KnowledgeGameplay` proposals combining fresh conclusions into at most one command. |
| `knowledge` | WorldKnowledge's local situation snapshot, typed queries/results, and inference coordination with freshness checks. |
| `km` | KM expression encoding, readable frame names, and printed-answer parsing. |
| `evidence` | Journal-to-KM mapping, bounded handoff, receipts, and replay. Unsupported/partial mappings enter review while supported work continues. |
| `session` | Authenticated identity/deployment binding, atomic recovery checkpoints, KM export, and drive-thread keepalive. |
| `prompt`, `util` | Prompt documents/token substitution/completion parsing and shared boundary normalization. |

Feature details: [Provisions](Provisions.md), [Wealth](Wealth.md), [Working Memory](WorkingMemory.md), and [Prompts](Prompts.md).

## Session flow

1. `AgentRuntime.start()` loads the enabled agent, ensures its KM player, prepares authentication/checkpoint state, and optionally attempts initial bootstrap. It starts idle; readiness does not guarantee bootstrap evidence acceptance.
2. Configured-player logon loads WorldKnowledge without consuming the login prompt. Attached hosts load it during play/bootstrap initialization. Confirmed remote bootstrap completion allows description reuse after fresh prompt/command verification. Explicit bootstrap forces full or selected recollection.
3. CommandChannel frames replies; observations update live state and immutable evidence. Bounded evidence handoff precedes dependent inference. Proposals are rechecked for freshness, identity, and command availability before dispatch.
4. Maintenance transfers evidence, exports the player, and checkpoints. Recovery replays matching historical journals before live evidence and clears historical tactical indexes; it never resends interrupted commands or restores current presence.

See [Authentication](Authentication.md), [Bootstrap](Bootstrap.md), [Play](Play.md), [World Knowledge](WorldKnowledge.md), and [Inference Requests](InferenceRequests.md).

## Persistence boundaries

KM assertion acceptance, player export, and local checkpoint success are independent outcomes. Review-held evidence is not accepted evidence; required unresolved records still prevent bootstrap completion or dependent synchronization. Export receipts do not prove a saved situation was reloaded by the service.

Agents and Prompts JSON files are test fixtures; production documents come from REST. There is no live MongoDB client or retired memory/knowledge snapshot client. Checkpoints preserve recovery state but cannot bypass login/bootstrap checks; `memory` only returns a review. See [Runtime Persistence](RuntimePersistence.md).
