# First Login Knowledge

## Startup and reuse

On first play, the runtime loads the configured player's retained KM situation, reusing the snapshot from `logon` when it belongs to the same session. A confirmed `som-bootstrap (t)` plus stored command descriptions allows reuse after the runtime verifies a fresh playing prompt and command list. Otherwise it runs full bootstrap. A local checkpoint cannot substitute for the remote marker. See [Authentication](Authentication.md) and [World Knowledge](WorldKnowledge.md).

With `bootstrap.initial: true`, startup attempts the same initialization before readiness and stays idle. It uses the configured saved profile, injected password or authentication, or an attached HostSession. Readiness and bootstrap evidence acceptance are separate outcomes. See [Agent Runtime](AgentRuntime.md).

## Full collection

1. **Login.** Read through the playing prompt and retain the login text as local evidence and in `WorldKnowledge.login_lines`. After binding the login, attempt to reset the player's KM completion marker to `f`. If the previous prompt was already consumed, request a fresh one with an empty line.
2. **Commands and help.** Parse `commands` and collect `help <name>` pages. Only the parsed server list grants command availability. The parser accepts the server's 12-character columns and legacy rows separated by multiple spaces. Blank prompt-framed and explicit missing help pages are retained.
3. **Areas and players.** Parse `areas` and `who`. Area credits support the current two-column layout with brace-delimited levels as well as legacy rows. The roster identifies the current character and other agent characters. A count-only reply can close the `who` exchange, but the full collection stage requires parsed players. See [Output Patterns](OutputPatterns.md).
4. **Room.** Parse `look` into live memory. If a titled room lacks a complete exit section and `exits` is available, request it separately. Merge only a recognized exit header and listing, including explicit none, captured in the same room revision. Preserve both sources and keep duplicate sightings distinct.
5. **Nonplayer discovery.** With a parsed roster, complete current presence, and available `consider`, probe only visible nonplayers with an unambiguous keyword. Apply results to the captured encounter and room revision. A complete, bound `Not in this room.` verdict is evidence that the room is safe. If a room or Mota refusal leaves a service type unknown and `heal` is available, a bare `heal` menu can identify one unambiguous visible healer. The probe does not buy a spell.

## Model enrichment

`bootstrap.defer: true` skips Ollama calls. The code default is `false`, and the checked-in `resources/agent.yml` sets it to `true`.

When enrichment is enabled and all three command prompts are available, bare `help` supplies categories before `commands`, then individual help pages cover server-listed and index-only names. Existing categories are preserved. Blank help pages skip model enrichment. Missing command prompts trigger raw command/help collection, while available room prompts remain eligible when Ollama is configured.

The `look`, `items`, `exits`, and `mobs` prompts receive the observed room text. Only the `look` response can enrich live room items, and only while the captured complete room observation remains current. Server observations retain authority over room names, exits, and presence. Model results retain source attribution, and failures preserve raw evidence. See [Prompts](Prompts.md).

## Reply framing and keepalive

`CommandChannel` reads through the playing prompt, acknowledges pagers, answers replacement prompts using `telnet.replace_existing`, and stops on auth rejection, a pending character save, or prompt timeout. `BootstrapExchange` drains unsolicited frames before sending and filters asynchronous replies while waiting. A rejected frame does not cause a resend. Promptless lines and timed-out replies stay partial. Restored command verification uses the same framing with separate provenance.

Exact unsolicited hunger and thirst notices can latch local needs even without a prompt. They add local provenance without satisfying a command reply or adding KM work. Other indeterminate or background output can enter evidence review. See [Provisions](Provisions.md).

During model waits or pending handoff/recovery, session keepalive can send an empty line after 30 seconds without input at a clean prompt boundary. Only the model HTTP call runs in its own worker. Game I/O and observation stay on the drive thread. Prompt-only keepalive replies stay local, and shutdown sends no keepalive.

## Evidence and completion

The journal retains original replies and derived evidence with source IDs. The attempt tracks its stage flags, exact required evidence IDs, and KM marker status. The roster is required for collection and retained locally for classification and review. Newly observed characters can produce separate transferable records. Selected commands/help, areas, complete room observations, applicable discovery records, and applied command metadata require acceptance. Optional room-item enrichment stays local.

| Status | Meaning |
| --- | --- |
| `incomplete` | A collection stage is missing or collection raised. A returned incomplete attempt switches the runtime to idle, and a play request that encounters this status raises retryable `bootstrap_incomplete`. An exception raised during collection propagates. |
| `awaiting_acceptance` | All collection stages passed. Bounded handoff processes required records and publishes the marker after acceptance. |
| `blocked` | Required evidence is unsupported or held in review. Supported work can continue, but review or discard does not count as KM acceptance. |
| `complete` | KM accepted the required evidence and the scoped player's `som-bootstrap (t)` marker. Publication retries an unsuccessful marker reset first. |

A successful bootstrap operation can return before evidence acceptance. Check the result's bootstrap status or subsequent progress events. KM player export and local checkpoint writes have independent outcomes. If collection stops after binding, shutdown can still attempt bounded handoff under the same identity checks. See [Evidence Handoff](EvidenceHandoff.md), [Operator Control](OperatorControl.md), and [Runtime Persistence](RuntimePersistence.md).

## Operator refresh

Bare `bootstrap` forces full recollection. `bootstrap <branch>` refreshes one branch while preserving unrelated knowledge and existing full-bootstrap progress.

| Branch | Collection |
| --- | --- |
| `commands`, `categories`, `help` | Refresh commands and help, the bare help index, or individual help pages respectively. The help branch discovers commands when it has no names to use. |
| `areas`, `who` | Refresh the corresponding catalog. |
| `look`, `items`, `exits`, `mobs` | Read a new room with `look`. The look branch uses all available room prompts. The other branches select their named prompt. Look and mobs refresh the roster when consider is available and can run nonplayer discovery. |

Selective refresh does not assert full completion. Both full and selective collection log command and reply summaries and reuse an existing INFO console handler when available.
