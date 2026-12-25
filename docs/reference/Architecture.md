# Architecture Map

`memory/WealthState` and `WealthItem` track actual coin denominations, typed owned gemstones, and explicitly assessed surplus gear. `observe/WealthReading` folds server money/inventory/identify/value replies; the ledger is session-owned and checkpointed. See [Wealth](Wealth.md).

Provision state/source dataclasses belong to `memory`; text readers to `observe`; source encoding to `evidence`; typed supplies/queries to `knowledge`; one-action choices to `play`. They reuse existing sockets, KM clients, journals, routes, and checkpoints. See [Provisions](Provisions.md).

The installable distribution is `som-agentic-player`, with all runtime modules under `src/som_agentic_player` and the Python namespace `som_agentic_player`. The public exports are `Agent`, `AgentConfig`, `AgentRegistry`, `AgentRuntime`, `AuthenticatedContext`, `HostSession`, `HostSessionStatus`, `HostSessionError`, `HostSessionBusy`, `RuntimeStatus`, `RuntimeEvent`, `RuntimeResult`, `RuntimeOperationFuture`, `RuntimeOperationResult`, and `RuntimeOperationError`. `src/main.py` and `src/cli` are source-checkout compatibility launchers and are excluded from the wheel. Installed launchers are `som-agentic-player` and `som-agentic-control`; `python -m som_agentic_player` and `python -m som_agentic_player.cli` also work. Configuration and credentials remain external.

This runtime logs an autonomous player into Springs of MUD. Agent identity/persona comes from som-server-modulith, prompts come from its prompt service, and gameplay knowledge belongs to the account/character's KM situation through som-nlp-service.

- `src/som_agentic_player/agent` owns agent documents, registry, collection fixture loading, and runtime configuration with shared YAML/mapping/Python validation. The Agents fixture remains for tests. See [Configuration](Configuration.md).
- `src/som_agentic_player/net/rest` owns agent/prompt retrieval, auth, saved connections, Ollama completions, and KM query/assert/player export. The retired memory/knowledge snapshot clients are absent.
- `src/som_agentic_player/net/telnet` owns the game socket and logon protocol, plus the push-based host session adapter, a private agent input queue alongside the host’s normal transcript, and command leases. See [Host Sessions](HostSession.md). `src/som_agentic_player/net/local` owns the operator control socket; `src/som_agentic_player/cli` is its invoker.
- `src/som_agentic_player/runtime` owns the single-use background worker, operation futures, correlated request futures, typed operation failures, and frozen status/events/results, and session assembly/cleanup. The CLI owns the optional operator listener and console rendering. See [Agent Runtime](AgentRuntime.md).
- `src/som_agentic_player/control` owns play/idle/bootstrap control and diagnostic output. `memory` displays a review; it does not write JSON snapshots.
- `src/som_agentic_player/memory` owns WorkingMemory, PlaySession, stable/provisional domain IDs, journals, and live state. It imports none of the gameplay packages. Historical presence cannot authorize a current action.
- `src/som_agentic_player/play` owns one observe-decide-act step. `KnowledgeGameplay` turns one fresh conclusion into one supported action.
- `src/som_agentic_player/channel` owns one game exchange and its failures. `CommandChannel` sends a line and reads through the playing prompt.
- `src/som_agentic_player/observe` owns server-text parsing. ObservationPipeline feeds live memory and immutable evidence from the same server reply.
- `src/som_agentic_player/text` owns the shared declarative output regex grammar and named-capture matcher. Transport prompt recognition, memory value parsing, bootstrap filtering, and observation consumers share these primitives without importing each other's gameplay code.
- `src/som_agentic_player/bootstrap` owns the first-login lesson. `BootstrapCompletion` publishes the bootstrap marker after collected evidence is accepted.
- `src/som_agentic_player/knowledge` owns the local WorldKnowledge cache, fresh inference requests, and the typed KM question results.
- `src/som_agentic_player/km` owns expression encoding and printed-answer reading.
- `src/som_agentic_player/evidence` owns journal mapping and handoff. RecoveryHandoff drains matching historical prefixes before live evidence; required unsupported work remains blocking.
- `src/som_agentic_player/session` owns login binding, atomic KM-era recovery checkpoints, and the KM player export. SessionBinding guards authenticated identity, connection, and deployment. KmPersistence exports the scoped player through the existing KM save endpoint. Automatic service reload of those exports remains a companion gap.
- `src/som_agentic_player/prompt` fills prompt tokens and reads completion results. LLM prompt fixtures remain unchanged.

Startup ensures the configured KM player, loads login settings and an optional validated runtime checkpoint, and starts idle. Initialization for each game connection reads its retained player-situation assertions into typed WorldKnowledge instances before bootstrap or gameplay sends commands. Confirmed remote bootstrap completion permits description reuse after current command availability is verified. Initial bootstrap and first play share this path; explicit bootstrap still recollects. The runtime no longer loads, migrates, or saves pre-KM memory/world-knowledge documents.

See [Authentication](Authentication.md), [Bootstrap](Bootstrap.md), [Play](Play.md), [Working Memory](WorkingMemory.md), [World Knowledge](WorldKnowledge.md), and [Runtime Persistence](RuntimePersistence.md).
