# Testing

Run `.venv/Scripts/python.exe -m unittest tests.TestWealth` for actual denomination/zero/unknown balances, protected parsing, typed gemstone groups, explicit surplus/retention policy, wanted/equipped gear protection, buyer quotes versus cash, mutation/freshness guards, and checkpoint isolation. See [Wealth](Wealth.md).

Run `.venv/Scripts/python.exe -m unittest tests.TestTraining` for `training [on|off]`, practitioner and trainer replies, situation last-room assertions, and spending at a stored room after a level change.

Run `.venv/Scripts/python.exe -m unittest tests.TestProvisionControl tests.TestHostRuntime tests.TestProvisions` for the `provisions [food|drink|off]` command. Coverage includes CLI rejection before socket creation, normalized grammar, worker-thread dispatch, idle-mode preservation, first-bootstrap activation, explicit inventory/source selection without invented hunger/thirst or consumption, status/cancel/retry, and checkpoint defaults.

Run `.venv/Scripts/python.exe -m unittest tests.TestProvisions` for provision need capture, inventory/type/content parsing, use/refusal/score feedback, source learning/publication, safe purchase/fill selection, bounded attempts, freshness, isolation, and checkpoint/replay behavior. The opt-in `tests.test_km_request_integration` also verifies generated provision assertions, the vessel-seller prerequisite, unrelated retained shops, idempotent retries, and cached-old versus fresh-new views against the real isolated KM engine without companion writes. See [Provisions](Provisions.md).

`tests.TestSafeRoomBootstrap` verifies consider-before-heal publication in both defer modes, safety without heal, immutable earlier room snapshots, checkpoint/legacy defaults, repeated looks, non-room verdicts, unbound/partial/stale/interleaved replies, explicit nullable boolean mapping, and rejection of malformed/model safety. The actual-KM integration suite exports the generated room flag and evaluates safe-room needs-evidence and area queries with an explicit test area link.

Safe-room cases in `tests.TestNpcBootstrap` cover service-menu discovery in both defer modes, selective mobs refresh, unchanged refusal reasons, readable NPC frames, combat-index removal, summary correction, repeated look/checkpoint retention, absent/partial menus, duplicate/hidden/player/unknown speakers, room changes, interleaved events, and accepted handoff. The actual-KM suite also exports a safe-room healer with its confirmed service type and empty combat index.

Room-review regressions in `tests.TestBootstrapServerReplies` and `tests.TestEvidenceReview` reproduce a large command/help catalog obscuring look details. They verify complete model text and source ancestry, server room/player authority despite conflicting model fields, explicit item-only application, preserved command enrichment, and nonmutating inspection of legacy checkpoints.

`tests.TestNpcBootstrap` covers raw and model-enriched server consider discovery, protected reasons and trailers, all normal verdicts, player exclusion, ambiguous targets, missing roster/command/room prerequisites, room changes during a request, selective refresh, checkpoint reconstruction, meaningful NPC symbols, protected index removal, and later reclassification. Run `.venv/Scripts/python.exe -m unittest tests.TestNpcBootstrap`. The opt-in actual-KM integration suite also projects a bootstrap into `Som-Npc` assertions and verifies the real `Som-Npc-View` attackable, unattackable, and needs-evidence conclusions.

`tests.TestReadableWorldFrames` covers readable room/exit/mobile/reading symbols, player/type/duplicate isolation, safe bounded labels, first-label stability, replay, request/observation isolation, query and gear references, invalid-record rollback, accepted-prefix resolution, and actual gameplay route execution using readable references. The opt-in actual-KM suite also asserts two linked readable rooms, duplicate mobiles and readings, exports the situation, checks destination links, and evaluates the route. Run `.venv/Scripts/python.exe -m unittest tests.TestReadableWorldFrames tests.test_km_evidence_adapter tests.test_knowledge_gameplay tests.test_runtime_persistence` without live services.

`tests.TestReadableAreaFrames` covers readable names for all 49 server areas, stable identity across catalog revisions/streams, player isolation, slug collisions, Unicode/injection-like names, bounded symbol length, and clearing/loading absent author and level metadata. The opt-in actual-KM suite also asserts, exports, reloads, and refreshes a readable area in an isolated retained situation. Run `.venv/Scripts/python.exe -m unittest tests.TestReadableAreaFrames tests.TestBootstrapAreaRanges tests.test_km_evidence_adapter` without live services.

`tests.TestLogonKnowledge` reproduces `logon` followed directly by `wk`, without play/bootstrap. It checks populated frames, untouched login input, idle mode and unknown live availability, snapshot reuse by play and selective bootstrap, reload on another login, unavailable-character preservation, retryable KM errors, and isolation from other characters. Run `.venv/Scripts/python.exe -m unittest tests.TestLogonKnowledge tests.TestRuntimeOperations tests.TestRuntimeConfiguration` without live services.

`tests.TestWorldKnowledgeControl` covers `wk` grammar/CLI dispatch, unloaded versus empty snapshots, root/frame/assertion navigation, nested paths and reference links, unknown facets and literal kinds, list paging, complete large Unicode text through bounded framed replies, bad targets, and mode preservation. `tests.TestHostRuntime` verifies current-snapshot lookup on the runtime worker without extra KM/game calls. Run `.venv/Scripts/python.exe -m unittest tests.TestWorldKnowledgeControl tests.TestHostRuntime` without live services.

`tests.TestSituationKnowledge` covers all-slot typed assertion mapping, unknown frames and facets, nested values/quotes/comments, JSON round trips, atomic projection, identity isolation, failed/incomplete replies, once-per-connection loading, and descriptive-cache reconstruction. `tests.TestHostRuntime` covers initialization ordering, completion reuse, new host leases, uncompleted markers, forced selectors, and retryable failures. The opt-in `tests.test_km_request_integration` also downloads an actual isolated situation containing command, area, room, mobile, gear, and inference frames and hydrates WorldKnowledge. Run `.venv/Scripts/python.exe -m unittest tests.TestSituationKnowledge tests.TestHostRuntime tests.test_command_availability tests.test_knowledge_view tests.test_runtime_persistence` without shared services.

`tests.TestBootstrapSelection` covers every selective bootstrap branch in raw and model modes, exact request scope, retained knowledge/availability, command discovery for help, unchanged full-bootstrap acceptance gates, rejected selectors, drive-thread dispatch, and queued socket acknowledgments. `tests.TestHostRuntime` also exercises selectors through the worker and host transport and verifies that a first selective refresh cannot skip full bootstrap before play. Run `.venv/Scripts/python.exe -m unittest tests.TestBootstrapSelection tests.TestHostRuntime tests.test_bootstrapper tests.test_player_control` without live services.

Jenkins runs the deterministic unit suite through `sh ./deploy.sh` using `python -m ci.run_tests`. This discovers both `Test*.py` and `test_*.py`, excludes live game/service tests and the opt-in KM integration test, and writes JUnit XML under `build/ci/test-results`. Localhost control tests remain included. See [Publishing](Publishing.md) for Jenkins configuration and installed-wheel checks.

Use `unittest`. Tests add `src` to `sys.path` and import runtime modules through `som_agentic_player`. `tests.test_package_imports` checks every runtime module against conflicting host package names, verifies imports leave process state unchanged, and exercises both namespaced and compatibility launchers from another working directory. `tests.TestControlServer` binds `127.0.0.1` on an ephemeral port. `tests.test_live_logon` connects profile `SpringsOfMUD` and logs on its lowest-level character when that profile's auth service and telnet port are accepting connections. It skips when they are not. `tests.test_live_working_memory` uses that same logon. `test_live_working_memory_mobiles` records a mobile from the live room and a `ConsiderOpponent`. `test_live_working_memory_players` records another player from `who` and `look`, including that player's auras, room, and `ConsiderOpponent`, and reads agent character names with `GET /api/v1/agents`. `test_live_working_memory_rooms` records two rooms after one move. Each test quits before it returns, and each skips when auth or telnet is closed. `test_live_working_memory_players` also skips when som-server-modulith is closed. `tests.test_live_command_bootstrap` uses that same logon. It sends bare `help` and asks the `categories` prompt, then sends `commands` and asks the `commands` prompt, then sends `help` for each command in that list and for any help-index command the list omitted. Each page goes to the help prompt. A command the index did not categorize asks that prompt for a category as well. It writes `tests/output/test_live_command_bootstrap.json` with every Ollama prompt and raw response, then quits. `test_live_help_categories` sends only bare `help`, asks the `categories` prompt, writes `tests/output/test_live_help_categories.json` with that prompt and raw response, and quits. It does not send `commands` or read individual help pages. Both load prompts with `GET /api/v1/agent-prompts`. Both skip when auth, telnet, Ollama, or som-server-modulith is closed. The other tests do not open a telnet session or call a live auth, agent, prompt, memory, knowledge, or model service.

`tests.TestAgentRuntime`, `tests.TestRuntimeSessionCleanup`, and `tests.TestRuntimeCli` exercise asynchronous readiness, serialized operations, reconnect invalidation, queue bounds/cancellation, event isolation, detached/final reviews, partial-startup cleanup, shutdown failures, and the standalone listener/console adapter without live services.

`tests.TestAgentConfig`, `tests.TestRuntimeConfiguration`, and `tests.TestAuthenticatedContext` cover shared validation, legacy YAML defaults, explicit path bases, disabled local storage, file-free startup, injected credentials/authentication, service identity checks, and unchanged login/telnet contracts.

`tests.TestHostSession` and `tests.TestHostRuntime` cover the unchanged human-player transcript and an independent agent observation queue, exclusive leases, manual/agent handoffs, real bootstrap through a host adapter, stale binding invalidation, prompt framing, disconnect, uncertain sends, timeout recovery, and explicit borrowed/owned closing policies without live sockets or companion changes.

`tests.TestRuntimeOperations` covers immutable structured results, correlated acceptance/start/completion/failure/cancellation events, typed preconditions, sanitized fatal errors, persistence snapshots, and CLI compatibility.

Run focused tests for the area you changed:

```powershell
python -m unittest tests.TestRuntimeOperations
python -m unittest tests.TestHostSession tests.TestHostRuntime
python -m unittest tests.TestAgentConfig tests.TestRuntimeConfiguration tests.TestAuthenticatedContext
python -m unittest tests.TestAgentRuntime tests.TestRuntimeSessionCleanup tests.TestRuntimeCli tests.test_package_imports
python -m unittest tests.test_agent_collection
python -m unittest tests.test_agent_client
python -m unittest tests.test_auth_client
python -m unittest tests.test_connection_catalog
python -m unittest tests.test_account_session
python -m unittest tests.test_player_session
python -m unittest tests.TestHelpReader
python -m unittest tests.TestWorldReader
python -m unittest tests.test_bootstrapper
python -m unittest tests.test_command_categorizer
python -m unittest tests.test_command_list
python -m unittest tests.test_command_availability
python -m unittest tests.test_command_channel
python -m unittest tests.TestConsiderMemory
python -m unittest tests.TestAggressiveMobiles
python -m unittest tests.TestCommands
python -m unittest tests.TestAuras
python -m unittest tests.TestConversations
python -m unittest tests.test_prompt_tokenizer
python -m unittest tests.test_prompt_client
python -m unittest tests.test_ollama_client
python -m unittest tests.test_km_client
python -m unittest tests.TestKmPlayer
python -m unittest tests.test_level_question
python -m unittest tests.test_gameplay_engine
python -m unittest tests.test_explore
python -m unittest tests.test_play_session
python -m unittest tests.test_session_evidence
python -m unittest tests.test_km_evidence_adapter
python -m unittest tests.test_evidence_handoff
python -m unittest tests.test_inference_freshness
python -m unittest tests.test_knowledge_view
python -m unittest tests.test_knowledge_gameplay
python -m unittest tests.test_runtime_persistence
python -m unittest tests.test_observation_identity
python -m unittest tests.test_player_control
python -m unittest tests.test_gameplay_output
python -m unittest tests.TestControlProtocol
python -m unittest tests.TestControlServer
python -m unittest tests.test_initial_bootstrap
python -m unittest tests.test_logging
python -m unittest tests.test_live_logon
python -m unittest tests.test_live_working_memory
python -m unittest tests.test_live_command_bootstrap.TestLiveCommandBootstrap.test_live_help_categories
python -m unittest tests.test_live_command_bootstrap
python -m unittest discover -s tests
```

When changing collection documents, auth parsing, the logon line, or first-login parsing, extend these tests with a fixture or the real `resources/collections/SOMDB.Agents.json` snapshot. Parser tests feed server-shaped text and do not open a socket.

`tests.test_play_session` covers live review serialization, clear/isolation, and score parsing/state updates. `tests.test_gameplay_engine` covers engine recreation with the same memory, preservation of consider/travel/combat/prompt state, unusable-reply suppression, and interrupted exchanges that remain pending without being resent. `tests.test_explore` covers the disabled explore switch, cautious directional scans, the steady room scan, bold movement without scan, KM assertion text for a newly visited room, and skipping an untraveled exit only when a scanned mobile is already known to be aggressive. These tests use fake channels and do not call live services.

`tests.test_observation_identity` covers complete/partial replacement, duplicate room/being/item identities, absent and returning mobs, encounter-bound freshness, nullable flags, duplicate identities, prompt framing, refused/uncertain/confirmed movement, forward-only edges, failed fleeing, player classification, and stale model enrichment. It uses fake channels and source-shaped room text, without live game or KM calls.

`tests.test_command_list` verifies shared immutable values, normalization, ordered merge/replacement, and legacy description behavior. `tests.test_command_availability` verifies fresh-login command checks, help-only migration, revocation, known-empty versus unknown availability, KM index replacement, metadata ownership, prohibited verbs, and failure behavior with fake channels and patched startup clients.

`tests.test_session_evidence` covers immutable ordering/source links, local review and legacy isolation, both defer modes, partial/missing pages, interrupted bootstrap and gameplay, model failure/staleness, forced attempts, fresh prompt synchronization, shared replacement, restored availability, and the completion acceptance gate. KM reasoning failures and cross-player completion are exercised with fakes; these tests do not claim a live KM round trip or durable saving.

`tests.test_km_evidence_adapter` covers deterministic prefix replay, player/stream isolation, metadata versus availability, ordered replacement and emptiness, quoting/reserved constants, listed-area semantics, provisional room/encounter identity, directed edges and unknown door prerequisites, historical versus tactical membership, fresh considers, confirmed gear validation, source permissions/loot prerequisites, source provenance, malformed-prefix isolation, and unsupported records. Tests compare generated plans and do not submit them to live KM or acknowledge the journal.

`tests.test_evidence_handoff` covers per-expression failure/timeout replay, bounded requests and batches, cadence/backoff, unsupported gaps and contiguous coverage, receipt preservation, bootstrap marker retries, session binding/reconnect isolation, query gating with local safety, idle maintenance, and graceful shutdown including interrupted bootstrap. Fake HTTP checks verify scoped timeout overrides. These tests exercise the drive lifecycle without live sockets or KM calls.

Handoff cadence regressions also reproduce the 53-record all-blocked loop across 250 drive ticks, verify that blocked records do not count toward immediate-volume triggers, and check normal-interval processing of small new work. Keepalive coverage verifies that no-work blocked returns still permit periodic Enter without acknowledging unsupported records.

`tests.TestBootstrapOutcomes` covers immediate bounded continuation below the volume threshold, restored normal cadence for later new work, actionable persisted required-evidence blocks, completion with unrelated nonrequired gaps, a missing-look error and typed play rejection without evidence loss, and one-time runtime error reporting across repeated maintenance ticks. Run `.venv/Scripts/python.exe -m unittest tests.TestBootstrapOutcomes tests.test_session_evidence tests.test_evidence_handoff tests.TestHostRuntime tests.TestRuntimeOperations` without live services.

`tests.test_inference_freshness` covers unique deterministic namespaces, immutable inputs, input/goal revisions, superseding contexts, tagged results and one-time acceptance, mid-evaluation changes, action-boundary rejection, baseline isolation, additional question builders, and historical checkpoint boundaries. `tests.test_km_request_integration` is opt-in via SOM_KM_SOURCE and a working JDK; it verifies changed score/presence/map/aggression/gear in one actual retained KM session without sockets or companion writes. See [Inference Requests](InferenceRequests.md) for the command and dependency expectations.

`tests.test_knowledge_view` verifies the structured KM reader, nil/empty/false distinctions, escaped nested attempts, typed facts/conclusions, narrow query dispatch, cache hits and invalidation, failed refresh/reasoning behavior, and prediction/checkpoint isolation. The existing opt-in `tests.test_km_request_integration` also evaluates and decodes command/area/route/mobile/gear projections against the actual local engine, including blocked, planned, and complete gear cases.

Step 10 adds 22 socket-free gameplay/outcome tests in test_knowledge_gameplay. The actual-KM retained-session test also decodes empty, dangerous, and incomplete aggression assessments. Gear action tests provide explicit identity/assessment contracts; they do not claim the raw game text produces those contracts.

`tests.test_runtime_persistence` contains 32 socket-free checkpoint/export/recovery regressions. Run `.venv/Scripts/python.exe -m unittest tests.test_runtime_persistence`. The existing actual-KM test also verifies that clearing old command/gear indexes prevents stale availability after replay. See [Runtime Persistence](RuntimePersistence.md).

The pre-KM memory/knowledge persistence clients, serializers, fixtures, and their format-only tests are retired. `test_world_knowledge` covers local checkpoint descriptions; `test_memory_diagnostics` covers the file-free operator review. The 33 checkpoint tests from step 11 now retain 32 applicable tests after removing the retired REST-shape assertion.

## Final step-12 verification

On 2026-11-28, 384 selected tests passed with no failures, errors, or skips. This run included all non-live test modules except TestControlServer and TestControlProtocol, plus the four socket-free control grammar/dispatch/usage tests. SOM_KM_SOURCE and SOM_KM_JAVA enabled the actual isolated retained-session KM test; without that opt-in it skips. The stale agent-fixture and NLP-origin assertions now match the preserved repository data/configuration.

An isolated localhost control round-trip still fails at socket.create_connection with Windows PermissionError 10013, despite successful bind/listen. The full socket-test attempt was bounded and stopped after its remote-peer socketpair case stalled. Local socket round-trip success and live gameplay/service validation are not claimed. No production socket behavior was changed to accommodate the environment.

The final run covers freshness after evidence changes, duplicate room/encounter identity, nil versus empty/false, partial replay, player/deployment isolation, gear evidence versus projections, untrusted checkpoint restoration, and accepted assertions followed by export failure. The retired memory/knowledge snapshots are not migrated or restored. Source checks verify removal of the old paths while agent/login/prompt inputs remain intact.

`tests.test_item_targeting` covers identity-specific numbered pickup, duplicate source keywords, prefix/alias matching, unknown preceding objects, partial/stale observations, enrichment order, duplicate raw lines, later server reorder, checkpoint metadata, and invalid selectors. Tests use observed object order and explicit assessments without live sockets or companion changes.

`tests.test_gear_completion` covers the transition from corroborated gear completion to a fresh level request, completion without a level goal, queued routes, partial/invalidated/model-only/contradictory evidence, checkpoint failure, and preserving the wait behavior of unfinished objectives.

`tests.test_prompt_frames` covers every split point of a mixed asynchronous frame, distinct prompts in one drain, partial experience attribution, interrupted-action continuation, gate-error retention, checkpoint reconstruction, duplicate arrivals/departures, player classification, floor-item selector invalidation, third-party and incoming combat, weather/daylight messages, speech channels and quoted feedback, socials/unknown text, event ordering around room snapshots and deaths, required refreshes, protected help examples, refusal handling, and explicit unsupported KM event mappings. Run `.venv/Scripts/python.exe -m unittest tests.test_prompt_frames`.

`tests.TestOutputMatching` covers named/optional/empty captures, capture-free success versus no match, matching modes and flags, compiled patterns and invalid patterns, overlapping rules with colliding group names, duplicate lines and preserved source indices, dynamic rule additions at every fragment boundary, and help/speech candidates that must not become live feedback. Run `.venv/Scripts/python.exe -m unittest tests.TestOutputMatching tests.test_prompt_frames`.

`tests.TestServerOutputContract` covers 155 source-derived message examples, all 49 current area credits, all 1,360 retained social templates, compact exits and movement guards, furniture and item separation, signed scores, prompt variants, consider verdicts, special speech, and symbolic commands. Its fixture is local and does not read a sibling checkout or call live services. See [Server output contract review](OutputPatterns.md) for the source inventory, fixes, and remaining free-form description/prompt gaps. The 2026-12-10 deterministic `python -m ci.run_tests --no-sockets` run passed all 641 tests.

`tests.TestEvidenceProjection` adds 16 socket-free regressions for large accepted prefixes, deadline and record-count yields, slow-record progress, deterministic retries/rewinds, changed prefixes and historical streams, coordinator reconstruction, source validation, player namespaces, identity changes, and malformed-record transaction isolation. Run `.venv/Scripts/python.exe -m unittest tests.TestEvidenceProjection tests.test_evidence_handoff tests.test_km_evidence_adapter`.

`tests.TestKmPlayer` covers first-time initialization from `nil`, `()`, and generic `(Thing)` placeholders, whitespace variants, reuse without another declaration, retained scoped facts, incompatible/mixed types, failed reasoning/assertions, unconfirmed creation, and idle-runtime readiness after first-use initialization. These tests use fake KM clients and do not mutate a live KM session.

`tests.TestBootstrapExchange` reproduces unsolicited healer prompts overtaking command replies, promptless hunger/thirst and unknown notifications queued during model calls, help-index rejection during command discovery, retained local notification evidence without delaying sends or contaminating help, bounded timeout of actual requests without resending, paged help, authentication rejection, and restored command verification. A 24-command model bootstrap completes with promptless notifications injected after every model call. Run `.venv/Scripts/python.exe -m unittest tests.TestBootstrapExchange tests.test_bootstrapper tests.test_command_channel tests.test_session_evidence tests.test_command_availability` without live services.

`tests.TestCommandPublication` covers a 160-command bootstrap with exactly 160 stable command frames and 481 expressions including raw/enriched help updates, unchanged observations acknowledged without HTTP calls, ordered revocation/re-enabling, index-only help, cross-stream publication after recovery, explicit stale-metadata clearing, deterministic reconstruction, malformed-record cache rollback, and failure receipts before a no-op. Run `.venv/Scripts/python.exe -m unittest tests.TestCommandPublication tests.TestReadableCommandFrames tests.test_km_evidence_adapter tests.TestEvidenceProjection tests.test_evidence_handoff tests.test_runtime_persistence` without live services. The opt-in actual-KM test also verifies that raw/enriched help replace the same command frame, the index remains a single entry, and a fresh stream clears prior category/help values.

`tests.TestSessionKeepalive` covers 30-second idle timing, normal-input resets, CRLF wire bytes, pending/partial/failed/disconnected exchanges, changed identity, unsolicited healer prompts, model errors, a blocked bootstrap model while Enter stays on the drive thread, multi-minute bounded handoff without assertion repeats, prompt-only local provenance, and shutdown suppression. Run `.venv/Scripts/python.exe -m unittest tests.TestSessionKeepalive tests.TestBootstrapExchange tests.test_bootstrapper tests.test_command_channel tests.test_evidence_handoff tests.TestHostRuntime tests.TestHostSession` without live services.

Run `python -m unittest tests.TestSavedProfileAuthentication tests.test_account_session tests.TestAuthenticatedContext` for UI-profile auth URL precedence, exact login payload/path, empty-URL and ephemeral-credential fallback, failed-switch state preservation, configured-service enforcement for injected contexts, and secret-free endpoint rejection. These tests use injected HTTP clients, not live credentials or services.

`tests.TestBootstrapServerReplies` reproduces the full Temple Altar reply with autoexits disabled, separate exits with raw-source references, explicit no-exit rooms, invalid/header-only exits, a room revision between replies, blank completed help without a model call, area-catalog mapping, and 20 healer keepalive cycles without transferable backlog growth. Unknown notifications remain eligible evidence. Run `.venv/Scripts/python.exe -m unittest tests.TestBootstrapServerReplies tests.TestBootstrapExchange tests.test_prompt_frames tests.test_session_evidence`.

`tests.TestGoalViewHandoff` covers readable player/purpose goal-view symbols, distinct observation/session/request identities, matching query references, fragmented background provenance, conservative handling of unknown/command/combat frames, and idle polling on every bounded handoff pass without backlog growth or repeated assertions. Run `.venv/Scripts/python.exe -m unittest tests.TestGoalViewHandoff tests.TestSessionKeepalive tests.test_inference_freshness`. The optional actual-KM request suite also exercises the renamed inference views.

`tests.TestEvidenceReview` covers healer/indeterminate routing, unsupported and partial plans without partial submission, repeated review-only maintenance, supported work behind review items, exact-ID and bulk discard, paged listing/full raw-source inspection, checkpoint round trips including archived sessions, legacy journals, rejected dispositions, grammar validation, and required-bootstrap nonacceptance. `tests.TestHostRuntime` verifies review/discard run on the runtime worker without changing mode. Run `.venv/Scripts/python.exe -m unittest tests.TestEvidenceReview tests.test_evidence_handoff tests.TestHostRuntime tests.TestControlProtocol tests.test_runtime_persistence`.

`tests.TestBootstrapAreaRanges` maps all 49 source-derived server catalog ranges, checks numeric separators, recognized nonnumeric labels without invented bounds, unknown/reversed ranges, complete and promptless hunger/thirst frames, mixed healer notifications, fragmented idle polling during bootstrap, and normal review outside bootstrap. Run `.venv/Scripts/python.exe -m unittest tests.TestBootstrapAreaRanges tests.TestBootstrapExchange tests.test_km_evidence_adapter`.

`tests.TestBootstrapAcceptanceScope` runs raw and model-enriched bootstrap through EvidenceHandoff to an actual completion marker using fake KM receipts. It verifies local roster classification, player sightings in required server room evidence, optional room-item review without acceptance, required command enrichment, failed-assertion gating, exactly one completion marker, and checkpoint reconstruction. Run `.venv/Scripts/python.exe -m unittest tests.TestBootstrapAcceptanceScope tests.TestBootstrapOutcomes tests.test_session_evidence`.
