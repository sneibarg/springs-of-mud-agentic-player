# Evidence to Knowledge Machine

KmEvidenceAdapter produces deterministic, player-scoped EvidenceMapping plans from immutable journal prefixes. It does not submit HTTP requests, acknowledge observations, or prove durable saving. EvidenceHandoff handles those submission receipts; KmPersistence and runtime checkpoints remain separate.

| Status | Meaning |
| --- | --- |
| mapped | All selected facts have supported expressions. Acknowledgment still requires successful submission. |
| partial | Some expressions are supported, but required fields remain unmapped. The record stays pending. |
| unsupported | No safe supported plan exists. Keep the record pending and its reason visible. |
| local | Provenance/diagnostic data is outside the transfer selection. |

## Deterministic prefixes and identity

The record must belong to its journal, with valid sequence/stream/source references. Planning reads only that prefix. A disposable EvidenceProjection cursor resumes prefix folding across bounded handoff passes and reuses the latest plan for retries. Older uncached requests rebuild their prefix; later appended records cannot alter an earlier result. Cached records and historical stream boundaries are checked before reuse. Mapping state uses copy-on-write containers so malformed records cannot partially mutate retained indexes. Older journals supplied by EvidenceHandoff must match agent/account/character/player/deployment ownership. Prefix seeding retains historical explored-room and mobile indexes when a new journal publishes replacement membership. Applied model enrichment requires matching server source records and retains separate attribution. Failed/malformed records cannot corrupt the projection state used by later records.

KmSyntax owns quoting, reserved words, numbers/booleans, deterministic frame namespaces, and replacement assertions. User labels never become executable syntax. Snapshot frames include observation identity when changed/missing fields must not inherit stale values. Encounter and gear-piece IDs remain concrete identities. Opaque source/encounter keys and immutable payload contents survive runtime checkpoint reconstruction unchanged.

Command snapshots use readable symbols such as `*som-known-command-scan--<scope>`. The 24-character hexadecimal scope is a deterministic SHA-256 prefix over the player and observation identity, preserving separation between players, streams, and immutable revisions. Command punctuation and UTF-8 bytes are escaped as `_xx`; underscores are escaped too so distinct command names remain distinct. Availability indexes reference these same symbols. EvidenceHandoff submits every command assertion through KmPlayer to `/km/players/{player}/assertions`, so these facts belong only to that agentic player's situation; the readable symbol does not make them global. Other frame namespaces are unchanged.

Within a journal, command publication is incremental. A new or changed description creates one snapshot scoped to the observation that changed it; unchanged descriptions reuse their existing frames. The ordered availability index is replaced only when its referenced frames or membership/order change. A help page or model result therefore updates only the commands it actually changed, rather than cloning the whole catalog. Metadata for an index-only command cannot grant availability. Supported observations whose metadata and membership are unchanged produce a mapped plan with zero expressions, acknowledged by the serialized handoff without another HTTP request. Partial/unsupported evidence still keeps its mapping gaps. Projection caches are transactional, disposable, and reconstructed from the immutable prefix; each historical/live stream publishes independently so recovery index resets cannot suppress fresh availability.

Existing KM exports retain their original symbols. This naming change applies to newly generated assertion plans; it does not rename stored knowledge or bypass handoff receipt checks. Rebuilding existing knowledge requires an explicit reprojection/rebootstrap rather than editing an exported file.

## Supported facts

Command plans publish descriptions indexed by freshly observed availability; help does not grant availability. Area lists do not prove exploration. Complete room evidence establishes explored rooms and directed exit observations, retaining duplicates by ID. Historical sightings become mobile records with explicit player classification where known. Current tactical readings are distinct, encounter/visit-bound frames.

A route destination is withheld unless its destination room has been observed and both door prerequisite flags are explicitly assessed. Runtime None is unknown; KM omission must not silently turn it into no required action. Direction and known flags can still be expressed as a partial plan.

Complete server experience observations can replace a concrete known encounter's som-mobile-experience and som-mobile-experience-level. The producer requires an unambiguous current nonplayer death/gain association and known character level; unattributed gains stay local. The adapter validates server provenance, an indexed encounter, integer yield, and positive integer level. Historical yield does not promise another gain.

## Explicit gear input contracts

A server gear_state payload requires state_id, confirmed true, complete owned piece objects, equipped owned IDs, nonnegative integer coins, observed room_id, and character level. Optional alignment_side and defeated encounter IDs retain explicit meanings. Pieces have item_id and supported descriptive/keyword/slot/usability/alignment fields. Equipment membership must be unique and owned; missing or null assessments are not affirmative evidence.

A server gear_sources payload replaces a complete ordered sources list, including explicit empty revocation. Sources identify kind (room/shop/corpse/mobile/player), source_id, item, observed room_id, and non-room holder_id. Optional price, available, permitted, accessible, requires, loot_known, model_known, assessed_level, risk, and yields are validated. Loot bundles include the offered piece. Model output and raw room objects never confirm ownership, price, permission, access, or a combat/loot model.

The ordinary text parsers still lack stable gear-state/source identity producers and room-area/wander assessments. These contracts are explicit inputs; callers must not fabricate them to make a plan run. [Gameplay consumers](FeedbackGameplay.md) revalidate supported proposals against current local evidence.

## Retained gaps and recovery

Roster evidence has no agreed roster index; generic score/progress and combat offload fields are not historical mobile facts. Applied room-item enrichment lacks a full gear/observation mapping. Unsupported records remain pending and block dependent questions, including during historical replay. No pre-KM memory/knowledge snapshots or collection adapters are used as a fallback.

See [Evidence Handoff](EvidenceHandoff.md), [Inference Requests](InferenceRequests.md), and [Runtime Persistence](RuntimePersistence.md) for authentication, retries, freshness, export, and recovery. Tests exercise deterministic mapping and actual local KM semantics without editing companion repositories.
