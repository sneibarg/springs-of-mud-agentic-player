# Collection Data

Agent identity and LLM prompts are served by `GET /api/v1/agents` and `GET /api/v1/agent-prompts`. Their JSON fixtures remain `resources/collections/SOMDB.Agents.json` and `SOMDB.Prompts.json`. The agent document keeps identity, persona, account/character names, enabled state, and ordinary tuning. Saved login settings remain in `resources/connections.json`; do not expose its credentials in logs.

Pre-KM memory/world-knowledge persistence has been retired by user direction. `SOMDB.Memories.json`, the memory/knowledge REST clients and configuration, collection serializers/importers, and compatibility fallback paths have been removed. No old learned-state snapshots are migrated or preserved. The runtime does not read or write `/api/v1/agent-memory` or `/api/v1/agent-knowledge`. Existing companion-service database records are not touched by this repository change.

WorkingMemory owns live state and the evidence journal; WorldKnowledge exposes local observation descriptions and typed KM queries. Learned evidence is transferred to the player's KM situation and exported through its scoped save endpoint. Step-11 runtime checkpoints preserve pending work and recovery state independently; these new checkpoints are not the retired collection format. See [Runtime Persistence](RuntimePersistence.md).

The operator `memory` command returns a diagnostic review without writing a file. Agent, login, and prompt contracts are unchanged.
