# Evidence to Knowledge Machine

`KmEvidenceAdapter` turns immutable journal records into deterministic, player-scoped `EvidenceMapping` plans. It plans from the record's prefix, including earlier journals matched to the same owner and deployment. A disposable projection cursor can pause between records and rebuild an older prefix. Malformed payloads roll back projection changes. Applied model metadata requires matching server source records.

| Status | Meaning |
| --- | --- |
| `mapped` | The plan covers every selected fact. Unchanged command metadata and availability can produce a valid plan with zero expressions. |
| `partial` | The plan contains supported expressions and unresolved facts. Handoff sends no new assertions from that record and moves it to review. |
| `unsupported` | The record has no supported plan and enters review. |
| `local` | The record remains outside automatic transfer. |

Handoff submits fully mapped plans through the player's assertions endpoint and acknowledges them after KM accepts the plan. Player export and checkpoint writes have separate receipts. See [Evidence Handoff](EvidenceHandoff.md) and [Runtime Persistence](RuntimePersistence.md).

## Commands, areas, and characters

- **Commands.** Stable player-scoped symbols such as `*som-known-command-scan--<scope>` survive refreshes and replay. Publication updates changed descriptions and replaces the ordered availability index only when its membership or order changes. Absent category and help values are written as `nil` on replacement. Help and model metadata can describe index-only names. Only the server command list grants availability.
- **Areas.** A catalog replaces the player area index and records names, authors, and numeric bounds where available. Bounds accept whitespace, hyphen, and en-dash separators. Missing bounds and the labels `All` and `None` publish `nil` for both numeric slots. Unrecognized nonempty labels make the plan partial. Reversed bounds reject the record. Catalog membership does not establish exploration.
- **Characters.** A complete `who` can produce separate introductions for characters the runtime has not already recorded or loaded. The roster stays local for classification and review. A recognized self class/race pair publishes player class and race links. Another character gets a social bond with its own class and race links when recognized, or a name-only bond otherwise. An unrecognized self pair is skipped by the producer. Raw level, title, and flags stay in evidence.
- **Training inputs.** Mage, cleric, thief, and warrior map to intelligence, wisdom, dexterity, and strength, respectively. The race frame holds that class primary and an ordered race-primary sequence. Human is empty, elf is intelligence/dexterity, dwarf is strength/wisdom/constitution, and giant is strength/constitution. The train view reads those fields through the self race link.

## Rooms, encounters, and services

Complete room observations establish explored rooms and active directed exits. A destination link requires an observed destination and explicit booleans for both door prerequisites. An unassessed known destination makes the plan partial. A bound room refusal from `consider` can record `som-safe-room` on the existing explored room. Only explicit server-observed booleans supply a safety assertion.

Historical sightings are indexed separately from visit-bound tactical readings. Readable names preserve concrete room and encounter IDs, so identical labels can coexist. Reading and exit frames include observation identity. Reading goal views use observation identity, while inference goal views use session and request identity. Older frames can remain after a replacement index is published.

Server-confirmed NPC classifications keep a readable NPC frame. Protected or explicitly nonattackable beings leave the mobile index and tactical readings. A bound bare-heal menu can establish a healer while preserving the consider verdict. Confirmed `practitioner` and `trainer` types also publish their last explored room on the NPC frame. A practice reply reporting zero sessions alone cannot establish a practitioner.

Attributed server experience replaces the indexed encounter's yield and character level. The adapter requires an integer yield and positive integer level. Unattributed gains stay local. See [Feedback-driven Gameplay](FeedbackGameplay.md) and [Inference Requests](InferenceRequests.md).

## Provision and gear contracts

| Record | Required evidence and publication |
| --- | --- |
| `provision_sources` | Ordered, uniquely identified shop, food, or drink rows linked to complete server replies. Any supplied room or keeper ID must resolve to an explored room or indexed NPC. Scoped index replacement retains unrelated sources and avoids duplicate membership on retry. A known shop refresh can replace its linked supply rows. |
| `gear_state` | Server provenance, `state_id`, explicit confirmation, complete owned and equipped lists, coins, level, and an explored room ID. Equipped IDs must be unique and owned. Optional alignment and defeated encounter data are validated. Publishes an observation-specific state and updates the player's confirmed state pointer. |
| `gear_sources` | Complete ordered list of unique source IDs, each with kind, item, explored room, and a holder for non-room sources. Optional price, access, permission, risk, and loot assessments are validated. An empty list revokes the current source index. |

Needs, carried stock, and wealth readings stay local. Raw room objects and model enrichment alone supply neither confirmed gear ownership nor assessed opportunities. See [Provisions](Provisions.md), [Wealth](Wealth.md), and [Feedback-driven Gameplay](FeedbackGameplay.md).

## Review boundaries

Raw replies, the roster, and optional room-item enrichment are local provenance or review material. Transferable score/combat projections and unsupported events can leave mapping gaps. Supported later records can proceed, while active transferable review still gates dependent queries. A discard removes that review gate and retains the audit record. Bootstrap-required evidence still needs actual acceptance. See [Evidence Handoff](EvidenceHandoff.md) and [Bootstrap](Bootstrap.md).
