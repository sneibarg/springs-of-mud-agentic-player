# Architecture Map

The installable distribution is `som-agentic-player`, with all runtime modules under `src/som_agentic_player` and the Python namespace `som_agentic_player`. The public exports are `Agent`, `AgentConfig`, `AgentRegistry`, `AgentRuntime`, `RuntimeStatus`, `RuntimeEvent`, and `RuntimeResult`. `src/main.py` and `src/cli` are source-checkout compatibility launchers and are excluded from the wheel. Installed launchers are `som-agentic-player` and `som-agentic-control`; `python -m som_agentic_player` and `python -m som_agentic_player.cli` also work. Configuration and credentials remain external.

This runtime logs an autonomous player into Springs of MUD. Agent identity/persona comes from som-server-modulith, prompts come from its prompt service, and gameplay knowledge belongs to the account/character's KM situation through som-nlp-service.

- `src/som_agentic_player/agent` owns agent documents, registry, collection fixture loading, and runtime configuration. The Agents fixture remains for tests.
- `src/som_agentic_player/net/rest` owns agent/prompt retrieval, auth, saved connections, Ollama completions, and KM query/assert/player export. The retired memory/knowledge snapshot clients are absent.
- `src/som_agentic_player/net/telnet` owns the game socket and logon protocol. `src/som_agentic_player/net/local` owns the operator control socket; `src/som_agentic_player/cli` is its invoker.
- `src/som_agentic_player/runtime` owns the single-use background worker, operation futures, frozen status/events/results, and session assembly/cleanup. The CLI owns the optional operator listener and console rendering. See [Agent Runtime](AgentRuntime.md).
- `src/som_agentic_player/control` owns play/idle/bootstrap control and diagnostic output. `memory` displays a review; it does not write JSON snapshots.
- `src/som_agentic_player/memory` owns WorkingMemory, PlaySession, stable/provisional domain IDs, journals, and live state. It imports no play parsers. Historical presence cannot authorize a current action.
- `src/som_agentic_player/play` owns bootstrap, CommandChannel, observation parsing, evidence mapping/handoff, fresh inference requests, the typed WorldKnowledge view, and one-action gameplay consumers. ObservationPipeline feeds live memory and immutable evidence from the same server reply.
- SessionBinding guards authenticated identity, connection, and deployment. RecoveryHandoff drains matching historical prefixes before live evidence; required unsupported work remains blocking.
- RuntimePersistence/CheckpointStore own atomic KM-era recovery checkpoints. KmPersistence separately exports the scoped player through the existing KM save endpoint. Automatic service reload of those exports remains a companion gap.
- `src/som_agentic_player/prompt` fills prompt tokens and reads completion results. LLM prompt fixtures remain unchanged.

Startup ensures the configured KM player, loads login settings and an optional validated runtime checkpoint, and starts idle. Initial bootstrap or first play observes the game. Checkpoint command descriptions can skip repeated help bootstrap only after current availability is verified. The runtime no longer loads, migrates, or saves pre-KM memory/world-knowledge documents.

See [Authentication](Authentication.md), [Bootstrap](Bootstrap.md), [Play](Play.md), [Working Memory](WorkingMemory.md), [World Knowledge](WorldKnowledge.md), and [Runtime Persistence](RuntimePersistence.md).
