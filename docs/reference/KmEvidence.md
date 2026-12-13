# Evidence to Knowledge Machine

KmEvidenceAdapter produces deterministic, player-scoped EvidenceMapping plans from immutable journal prefixes. It does not submit HTTP requests, acknowledge observations, or prove durable saving. EvidenceHandoff handles those submission receipts; KmPersistence and runtime checkpoints remain separate.

| Status | Meaning |
| --- | --- |
| mapped | All selected facts have supported expressions. Acknowledgment still requires successful submission. |
| partial | Some expressions are supported, but required fields remain unmapped. The record enters operator review. |
| unsupported | No safe supported plan exists. Move the record to operator review with its reason visible. |
| local | Provenance/diagnostic data is outside the transfer selection. |

## Deterministic prefixes and identity

The record must belong to its journal, with valid sequence/stream/source references. Planning reads only that prefix. A disposable EvidenceProjection cursor resumes prefix folding across bounded handoff passes and reuses the latest plan for retries. Older uncached requests rebuild their prefix; later appended records cannot alter an earlier result. Cached records and historical stream boundaries are checked before reuse. Mapping state uses copy-on-write containers so malformed records cannot partially mutate retained indexes. Older journals supplied by EvidenceHandoff must match agent/account/character/player/deployment ownership. Prefix seeding retains historical explored-room and mobile indexes when a new journal publishes replacement membership. Applied model enrichment requires matching server source records and retains separate attribution. Failed/malformed records cannot corrupt the projection state used by later records.

KmSyntax owns quoting, reserved words, numbers/booleans, deterministic frame namespaces, and replacement assertions. User labels never become executable syntax. Snapshot frames include observation identity when changed/missing fields must not inherit stale values. Encounter and gear-piece IDs remain concrete identities. Opaque source/encounter keys and immutable payload contents survive runtime checkpoint reconstruction unchanged.

Commands use stable readable symbols such as `*som-known-command-scan--<scope>`, one per player and command name across observations and streams. The 24-character hexadecimal scope is a deterministic SHA-256 prefix over the player identity; the escaped command name completes the identity. Command punctuation and UTF-8 bytes are escaped as `_xx`; underscores are escaped too so distinct command names remain distinct. The legacy optional observation argument to `command_frame` is accepted but does not create a new entity. Availability indexes reference these same symbols. Every update replaces category and help with `now-has`, including explicit `nil` for absent fields, so a fresh prefix cannot inherit stale remote metadata. EvidenceHandoff submits assertions through KmPlayer to `/km/players/{player}/assertions`; the readable symbol does not make the facts global. Observation history remains immutable in the journal. Other frame namespaces are unchanged.

Within a journal, command publication is incremental. A new or changed description updates its stable command frame; unchanged descriptions require no write. The ordered availability index is replaced only when membership/order changes, not when help or category changes. A help page or model result therefore updates only the commands it actually changed. Metadata for an index-only command cannot grant availability. Supported observations whose metadata and membership are unchanged produce a mapped plan with zero expressions, acknowledged by the serialized handoff without another HTTP request. Partial/unsupported evidence still keeps its mapping gaps. Projection caches are transactional, disposable, and reconstructed from the immutable prefix; each historical/live stream publishes independently so recovery index resets cannot suppress fresh availability.

Existing KM exports retain their old revision symbols until an explicit cleanup of stored player knowledge. Reprojection/rebootstrap updates canonical frames and replaces the availability index, but does not delete orphaned revision frames. This change does not rewrite server-side export files, garbage-collect old frames, or bypass in-flight handoff receipt checks. Reusing an in-process receipt from the old mapping is rejected; process recovery resets and reconstructs receipts as documented.

## Supported facts

Command plans publish descriptions indexed by freshly observed availability; help does not grant availability. Area lists do not prove exploration. Complete room evidence establishes explored rooms and directed exit observations, retaining duplicates by ID. Historical sightings become mobile records with explicit player classification where known. Current tactical readings are distinct, encounter/visit-bound frames.

A server consider room refusal captures the current explored room in `room_updates` with `safe_room=true`. Projection replaces `som-safe-room` on that existing readable room frame and retains its map/index relationships. Explicit observed booleans map to `t`/`f`; unknown flags produce no safety assertion. Model and malformed safety values cannot alter the projection. Replay uses the captured record, so an older room observation cannot acquire a later safety finding.

Server `npc_service` records capture a bound, complete bare-heal menu identifying one visible nonplayer after a room/Mota refusal. They carry the identified target, confirmed healer type, and captured visit/beings through the same world projection as considers. They do not project generic combat/progress fields. The original consider mark remains unchanged; confirmed healers leave the mobile and tactical-reading indexes while retaining their readable NPC assertion.

A route destination is withheld unless its destination room has been observed and both door prerequisite flags are explicitly assessed. Runtime None is unknown; KM omission must not silently turn it into no required action. Direction and known flags can still be expressed as a partial plan.

Complete server experience observations can replace a concrete known encounter's som-mobile-experience and som-mobile-experience-level. The producer requires an unambiguous current nonplayer death/gain association and known character level; unattributed gains stay local. The adapter validates server provenance, an indexed encounter, integer yield, and positive integer level. Historical yield does not promise another gain.

## Explicit gear input contracts

A server gear_state payload requires state_id, confirmed true, complete owned piece objects, equipped owned IDs, nonnegative integer coins, observed room_id, and character level. Optional alignment_side and defeated encounter IDs retain explicit meanings. Pieces have item_id and supported descriptive/keyword/slot/usability/alignment fields. Equipment membership must be unique and owned; missing or null assessments are not affirmative evidence.

A server gear_sources payload replaces a complete ordered sources list, including explicit empty revocation. Sources identify kind (room/shop/corpse/mobile/player), source_id, item, observed room_id, and non-room holder_id. Optional price, available, permitted, accessible, requires, loot_known, model_known, assessed_level, risk, and yields are validated. Loot bundles include the offered piece. Model output and raw room objects never confirm ownership, price, permission, access, or a combat/loot model.

The ordinary text parsers still lack stable gear-state/source identity producers and room-area/wander assessments. These contracts are explicit inputs; callers must not fabricate them to make a plan run. [Gameplay consumers](FeedbackGameplay.md) revalidate supported proposals against current local evidence.

## Retained gaps and recovery

Roster evidence has no agreed roster index and is retained in the review queue pending KM roster support, while remaining available locally for classification. Applied room-item enrichment is also retained locally for review because it lacks a gear/observation mapping. Neither is selected for new automatic handoff or bootstrap acceptance. Generic score/progress and combat offload fields are not historical mobile facts. Older explicitly transferable records retain their original dispositions and are not falsely acknowledged. Unsupported records enter operator review and gate dependent questions until discarded, including during historical replay. No pre-KM memory/knowledge snapshots or collection adapters are used as a fallback.

See [Evidence Handoff](EvidenceHandoff.md), [Inference Requests](InferenceRequests.md), and [Runtime Persistence](RuntimePersistence.md) for authentication, retries, freshness, export, and recovery. Tests exercise deterministic mapping and actual local KM semantics without editing companion repositories.

Goal-view instances use readable `*som-goal-view-<player>-<purpose>--<digest>` symbols. Reading views include the observation identity in the digest; inference views include the full session and request identity. The suffix remains deterministic and player-scoped. A readable name does not merge historical snapshots or make an inference view current. Existing encoded frames are retained as historical service data.

Area catalog ranges accept both whitespace-separated bounds (`5 10`, `1  5`) and hyphen/en-dash bounds (`5-10`). Reversed ranges remain invalid. The server display labels `All` and `None` are recognized nonnumeric catalog metadata: their name/author facts can be published without a mapping error, while the original label remains in evidence. They do not fabricate numeric low/high values; numeric area-choice inference still requires explicit bounds. Unrecognized labels remain partial and enter review.
