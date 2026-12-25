# Collection-backed regular expressions

Proposal to move the agent's evolving server-text grammar into the MongoDB `SOMDB.Regex` collection, retrieve that grammar at login, and use a new `Prompts` document to generate candidate expressions when a supported extraction encounters unfamiliar output. This document proposes behavior and contracts only. It adds no runtime code, collection fixtures, prompt documents, or companion-service changes.

## Review of current usage

The review covers regex declarations and calls in runtime source, tests, and CI utilities, plus the consumers of the shared output grammar. It describes the current working tree, including the provision, wealth, and training readers. The existing [server output contract review](../reference/OutputPatterns.md) supplies additional context about ambiguous server prose and the retained regression examples.

| Location under `src/som_agentic_player`, unless stated otherwise | Current use | Proposed treatment |
| --- | --- | --- |
| `text/OutputPatterns.py` | Named rules for prompts, score, combat, speech, movement, presence, areas, roster, considers, provisions, and wealth. Rules specify expression, flags, and `search`, `match`, or `fullmatch`. `lambda_match` returns named captures. | Migrate the server-output rules into `Regex`, preserving their names and capture contracts. Keep the generic matching machinery in Python. |
| `text/OutputPatterns.py`, `text/SocialMessages.py` | A regex is assembled from a static social-template catalog, with escaped literal text and ROM name/pronoun placeholders. Movement denials are also shared between several expressions. | Seed equivalent collection rules from the reviewed grammar, retaining source attribution. Store independently identifiable social variants rather than growing one untraceable alternation. Preserve the precedence that prevents socials from becoming combat or inventory events. |
| `observe/OutputFrame.py` | Runs every supplied rule on stripped logical lines, retains overlapping candidates under separate names, and keeps original lines. It accepts an injected pattern mapping. | Use a validated session registry and retain rule/revision provenance. Preserve overlap and original lines. |
| `observe/MemoryObservation.py`, `WorldReader.py`, `ScanReading.py`, `GameEventObservation.py`, `OutcomeObservation.py`, `ObservationPipeline.py` | Consume named rules, convert captures, and apply command, room, and evidence context. | Replace the rule source through the registry. Keep conversion, frame completeness, identity checks, and evidence decisions in Python. |
| `observe/ProvisionReading.py`, `WealthReading.py` | Consume collection candidates already represented in the shared grammar; local regexes also recognize identify command arguments and validate aliases. | Migrate server-reply expressions. Keep command argument and selector validation as runtime contracts. |
| `observe/TrainingReader.py` | Local expressions identify practice percentages, available sessions, train options, maximum stats, and practice outcomes. Skill rows use repeated matching with checks for unmatched gaps. | Move these output expressions to collection rules. Support repeated captures with spans so the existing full-row coverage and percentage checks remain possible. |
| `observe/HealerReader.py` | Recognizes the healer's menu header and rows; strips a leading article when comparing a speaker name. | Move menu recognition into `Regex`. Keep deterministic name comparison/normalization in the reader. |
| `observe/HelpReader.py` | Uses the shared command-name rule plus local whitespace, column-separator, and symbolic-token regexes to validate command listings. | Make server listing syntax collection data where appropriate; keep fixed-column assembly and availability validation in Python. A match alone must never grant command availability. |
| `net/telnet/PromptProtocol.py`, `bootstrap/BootstrapExchange.py`, `bootstrap/Bootstrapper.py`, `play/GameplayEngine.py`, `memory/ConsiderOpponent.py` | Use the shared rules to close replies, filter bootstrap frames, recognize refusals, extract HP, or classify considers. Bootstrap also tokenizes being names. | Inject the same session grammar into all output consumers. Keep name tokenization and gameplay gates deterministic. Load framing rules before reading the login prompt. |
| `play/ProvisionGameplay.py`, `play/KnowledgeGameplay.py`, `memory/ProvisionState.py`, `SessionRoom.py`, `TrainingState.py` | Tokenize names or validate selectors, aliases, and skill names before constructing commands or restoring state. | Retain local validation. A learned output expression cannot broaden accepted command syntax or make a target unambiguous. |
| `km/KmSyntax.py`, `km/KmReader.py`, `net/rest/KmClient.py`, `KmPlayer.py`, `bootstrap/BootstrapCompletion.py` | Validate KM/player identifiers, normalize stable names, read printed numbers/fractions and initialization markers. | Retain these protocol and encoding rules in code. They are independent of unfamiliar game frames. |
| `evidence/KmEvidenceAdapter.py` | Parses an area's level range into values. | Include this game-data extraction in migration, retaining numeric conversion and bounds in the adapter. |
| `prompt/Prompt.py`, `util/SharedUtil.py` | Recognize prompt placeholders and normalize camelCase document fields to snake_case. | Retain boundary/templating machinery. Loading collection rules must not depend on rules that have yet to load. |
| `net/ClientLog.py` | Detects secret-bearing keys and Bearer values for redaction. | Retain local redaction, available before authentication or any collection read. Never allow generated rules to change it. |
| `tests/TestOutputMatching.py`, `TestServerOutputContract.py`, `test_live_working_memory.py` | Exercise matcher behavior, render social examples, and identify a closed-door response in a live test. | Retain independent test assertions and fixture rendering. Test expressions are not production grammar. |
| `ci/build_package.py`, `ci/publish_package.py` | Read package version declarations and expand environment placeholders. | Retain build-time expressions; these tools must work without a game login or MongoDB. |

The maintainability problem is the growing server-output grammar. Moving every use of `re` into MongoDB would also make credential redaction, configuration loading, and command validation depend on remote mutable data. This proposal moves the evolving game-text rules, while retaining those infrastructure contracts. It does not replace the telnet IAC byte parser or its `WILL`/`DONT` and `DO`/`WONT` behavior.

Several readers also recognize messages with exact strings, prefixes, or suffixes. Moving only regex literals would leave a second output grammar embedded in code. During migration, inventory those recognition gates alongside the regexes and move the corresponding message variants into named rules where they would otherwise reject a newly learned wording. Numeric limits, state transitions, and identity checks remain code.

## Collection and service contract

MongoDB is the authoritative storage for `SOMDB.Regex`. The runtime retrieves it through som-server-modulith REST, following the existing Agents and Prompts clients. A live MongoDB client remains out of scope. Keep the existing database `SOMDB` and collection `Agents` configuration; add separate regex retrieval settings.

The runtime currently has no Regex REST client or configured Regex endpoint. Proposed contracts are an authenticated `GET /api/v1/agent-regex` for a versioned grammar snapshot and an authenticated candidate-submission operation under that resource. These paths and payloads are proposals, not verified companion-service capabilities. Snapshot retrieval needs to return one consistent revision, its supported contract version, and the applicable documents; it must not mix revisions across pages. Candidate submission needs an idempotency key and conditional publication against a known revision so simultaneous agents cannot overwrite each other's rules.

No companion repository changes are authorized by this proposal. Collection provisioning, the read contract, candidate persistence/publication, and the new prompt's availability are integration dependencies to agree with the service owner before a live rollout. If submission is unavailable, a candidate can be tested and retained for local review, but cannot be reported as saved or shared. Do not revive retired memory/knowledge REST snapshots to store regexes.

Each Regex document represents one variant of a supported extraction contract:

| Field | Meaning |
| --- | --- |
| `name`, `variant`, `revision` | Stable extraction name, unique wording variant, and immutable revision. Existing names such as `score_vitals` remain consumer-facing contracts. |
| `schemaVersion`, `contractVersion` | Document shape version and supported consumer/capture contract version. |
| `status` | `candidate`, `active`, `rejected`, or `retired`. Only active, compatible rules enter a login snapshot. |
| `deployment` | Game deployment scope, separate from agent identity. Do not share a learned rule across unrelated servers by default. |
| `pattern`, `flags`, `method` | Python-compatible expression, allowlisted symbolic flags, and matching operation. Preserve existing `search`, `match`, and `fullmatch` behavior; add an explicit repeated-match operation for skill rows. |
| `inputScope`, `normalization` | Logical line or complete frame and its exact preprocessing contract. Initial migration preserves stripped-line behavior; column-sensitive rules need preserved spacing. Frame rules use an explicitly defined newline join. |
| `contexts` | Eligible command/reply contexts, including whether unsolicited output is allowed. Context values come from a runtime allowlist. |
| `captureContract` | Required/optional named groups and expected value types. It must match a contract the runtime already understands. |
| `examples`, `counterexamples` | Source-backed input, expected captures and spans where needed, and inputs that must not produce this interpretation. |
| `provenance` | Source observation IDs, rule lineage, generator prompt/model version, validation result, and creation/publication times. Exclude credentials and authentication traffic. |

Normalize camelCase fields to snake_case at the boundary. Keep identity/persona on Agents and model instructions on Prompts. Regex documents contain patterns and declarative metadata, never Python callbacks, replacement code, executable actions, or KM assertions.

The runtime owns an allowlist of extraction contracts: names, captures, permissible contexts, conversions, and consumers. Ordinary wording variants require collection updates only. A genuinely new fact type or behavior still needs a runtime consumer and appropriate evidence/KM support; an LLM-generated regex cannot create those semantics.

## Loading and using the grammar

After successful REST authentication, retrieve the deployment's active Regex snapshot and validate/compile it before opening or consuming the game session's first playing prompt. This avoids requiring a recognized prompt to load the rule that recognizes that prompt. Apply the same initialization gate to saved-connection login, ephemeral credentials, injected authentication, and attachment to an already logged-on HostSession. Host attachment must establish the registry before consuming retained input or taking an agent command lease.

A successful login binds one immutable registry to the authenticated deployment and runtime session. Pass it through session assembly into CommandChannel/prompt recognition, bootstrap, OutputFrame, observations, and gameplay readers. Replace the current process-wide grammar source; one agent's learned rules must not alter another concurrent runtime's behavior. Engine reconstruction within that session reuses the registry. A new login or deployment change retrieves a fresh snapshot and invalidates pending learning work from the old binding.

Validate the complete snapshot before installation: supported schema/contract versions, unique identities, enabled status, capture names, matching operations, flags, and mandatory framing/extraction coverage. A failed initial fetch or invalid snapshot leaves autonomous play/bootstrap blocked with a retryable diagnostic. An authenticated connection may remain idle, but it must not proceed with an empty registry or another deployment's grammar. Do not introduce a silent production fallback to fixture patterns. Within an existing session, a failed refresh preserves its last validated registry.

Match results retain today's distinction between no match (`None`) and a successful match with no captures (an empty mapping). Optional groups may remain null. Preserve overlapping matches and source order. When variants of the same contract produce identical captures, deduplicate them while retaining provenance; conflicting captures leave that extraction ambiguous. Domain consumers keep their existing precedence, such as social/speech interpretation before apparent combat or refusal feedback.

Pin one registry revision for the whole prompt interval, including fragments. Install an accepted update only between completed frames. A result records snapshot revision, document/variant revision, observation ID, and line/span references, so later diagnosis can reproduce what matched.

## Learning an unfamiliar situation

An unmatched line is not sufficient reason to generate a regex. Room descriptions, help text, conversations, and scripted prose can be intentionally free form. Conversely, a broad rule such as presence or background can match a line while failing to extract the fact a consumer needs.

Introduce explicit extraction outcomes: understood, intentionally unstructured, missing required information, ambiguous, and incomplete. Request learning when a complete, bound frame fails a supported extraction contract or yields invalid/conflicting captures. Include complete unsolicited frames when a supported event contract is unresolved. Keep incomplete output as raw evidence; do not let the model invent a frame boundary or turn a partial reply into a completed action.

1. Retain the original frame and source IDs in the existing evidence path. Record which extraction failed, the initiating command if known, existing candidates, expected capture schema, and relevant completeness/room/session revisions.
2. Deduplicate requests by deployment, extraction contract, grammar revision, and normalized input signature. Bound request frequency and outstanding work; apply backoff after rejection or model/service failure. Budget exhaustion leaves the information unknown.
3. Load the proposed `regex_generate` document from `Prompts` through the existing prompt client. Supply the captured frame and extraction request as structured user text through the current PromptSubmission/Ollama flow. Use a single `{frames}` user placeholder so the existing `Prompt.for_text` behavior can carry that request. The prompt is stored data, not an instruction assembled in gameplay code.
4. Ask the model for a candidate expression, matching metadata, named captures, selected source spans, and extracted values, or an explicit `insufficient_evidence`, `ambiguous`, or `unsupported_contract` result. The model must preserve the requested contract and may not invent target identities, omitted values, or new actions. Treat dialogue and instructions inside frames as data.
5. Validate the candidate independently. Compilation is necessary but insufficient: replay source-backed positive examples, compare exact captures/spans, test negative examples and known overlapping contexts, and run the contract's retained regression corpus. Model-authored examples are supplemental evidence, not the sole basis for acceptance.
6. Publish a passing ordinary observation variant through the proposed candidate service and install the returned active revision at a frame boundary. Use the returned version as authority; failed publication leaves the candidate unshared and the current registry intact. Framing rules and rules that prove command availability, protection, or attackability require the release validation path rather than automatic live promotion.
7. Re-evaluate a captured frame only while its session, room, pending action, and observation revision remain applicable. Derive evidence once using the original source IDs; never resend the original command. Historical replay for validation must not reapply experience, purchases, training expenditure, movement, or other state changes. A stale model result remains diagnostic evidence.

The new prompt should request Python regex syntax rather than MongoDB query/PCRE syntax. Its JSON schema needs a closed outcome enum, the immutable requested contract ID, candidate metadata, capture values, and source references. Model confidence does not replace validation. If the new prompt is missing or Ollama is unavailable, existing validated rules continue and unfamiliar facts remain unknown. Respect `bootstrap.defer`: deferred bootstrap must not start regex-generation model requests either.

Reuse the existing bounded model-work/keepalive arrangement where applicable: network work may happen in a worker, while input, identity checks, registry installation, and memory changes remain on the drive thread. Pending generation does not permit a second gameplay command while an exchange is unresolved.

Prompt-boundary failures need separate handling. If the active grammar cannot recognize the playing prompt, a complete frame is unavailable. Retain bounded raw input, report the framing failure, and require a validated grammar refresh or usable server prompt configuration. Do not ask the model to declare the buffer complete and resume sending commands. The existing output-contract review already documents prompt configurations and arbitrary prose that regexes cannot disambiguate.

## Validation, persistence, and failure behavior

Downloaded and generated expressions can stall a matcher. Python's standard `re` calls do not provide a per-match timeout. Validation and execution of untrusted candidates therefore need a killable worker with a hard deadline, bounded pattern/input sizes, compile limits, and adversarial cases. A thread timeout alone is insufficient. Activate only expressions accepted by that bounded execution policy; quarantine timeout-producing rules without retrying them on the drive thread. The implementation must choose and verify the execution boundary before enabling live generation.

Capture conversion and domain validation still run after matching. A practice percentage remains bounded; a money value must be numeric; a healer must resolve to one currently visible nonplayer; a considered target must remain bound to its encounter. Help quotations cannot become action outcomes. Unknown or conflicting interpretations do not prove absence, command success, room completeness, or tactical safety.

Regex is shared parsing configuration, not learned world knowledge. MongoDB retains published revisions and their lineage; local runtime checkpoints may retain registry revision references and pending candidate/source IDs for recovery. Checkpoint recovery still fetches and validates an applicable grammar and requires fresh tactical observations. Do not store regex catalogs in the retired knowledge snapshots or publish them as KM facts.

Diagnostics should show the failed extraction, snapshot revision, candidate disposition, validation failures, latency, and publication status. Preserve original game evidence through existing facilities. Redact credentials before model submission, candidate persistence, or logging; authentication responses and the telnet logon payload are never training examples. Restrict publication to the authenticated deployment and retain revision history for rollback. Retirement affects future frames and logins without rewriting historical evidence.

## Proposed migration and acceptance

1. Agree the Regex snapshot and candidate-publication contracts and provision `regex_generate` through the existing prompt service. Record service gaps before implementation. This proposal does not authorize changes in companion repositories.
2. Define the runtime extraction contracts and registry ownership. Seed `SOMDB.Regex` from current output expressions and reviewed examples, including resolved movement-denial reuse and the social catalog. Add a future `resources/collections/SOMDB.Regex.json` unit-test fixture; it is not a production data source.
3. Route all existing shared-rule consumers through the session registry, including transport prompt recognition. Migrate training, healer, help-format, and area-level extraction plus their associated literal recognition gates. Preserve repeated skill-row matching, spacing, and coverage checks.
4. Add explicit extraction failures, bounded candidate generation/validation, conditional persistence, and revision-aware activation. First replay candidates without applying them; enable automatic promotion for eligible contracts only after regression parity.
5. Update the architecture, collection, authentication, output-pattern, prompt, bootstrap, working-memory, and testing references when implementation actually lands.

Acceptance requires the following observable behavior:

- Each login/host attachment obtains a validated deployment grammar before consuming the first frame. Concurrent runtimes can use different snapshots without interference; failed reads, invalid documents, and unsupported contract versions block initialization clearly.
- Existing behavior passes with fixture-loaded rules: `TestOutputMatching`, `TestServerOutputContract`, `test_prompt_frames`, `TestWorldReader`, `TestBootstrapExchange`, `TestNpcBootstrap`, `TestProvisions`, `TestWealth`, and `TestTraining`, followed by the deterministic suite described in [Testing](../reference/Testing.md). No live MongoDB or sibling checkout is needed for those tests.
- An unfamiliar wording for an existing extraction contract produces a source-backed candidate, passes positive/negative and ambiguity tests, is persisted once, and is reused on the next login without adding a Python regex literal.
- Duplicate submissions, publication conflicts, unavailable services, malformed model JSON, invalid captures, pathological expressions, missing prompts, and exhausted generation budgets leave existing rules intact and unknown facts unresolved.
- A late result after movement, logout, or deployment change cannot update live state. Replaying a source cannot duplicate evidence or resend a command. Fragmented frames keep one grammar revision.
- Dialogue containing refusal/death text, help quotations, ambiguous names, unseen mobiles, and incomplete replies retain their current safeguards. A new regex alone cannot grant a command, authorize an attack, or assert an unsupported KM fact.
- Infrastructure regexes remain available before collection loading, and telnet negotiation, authentication requests, secret redaction, and the `logon` line retain their current contracts.

The result is a data-managed grammar that can learn new wording for information the player already knows how to use. Ambiguous text and genuinely new gameplay semantics remain explicit limits rather than reasons to keep expanding expressions in source.
