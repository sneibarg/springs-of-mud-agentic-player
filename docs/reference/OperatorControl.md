# Operator Control

The agent process listens on `control.host` and `control.port` from `resources/agent.yml`. The default is `127.0.0.1:9711`. The host must be localhost. `ControlServer` binds that address, accepts one connection at a time, and requires the peer to be `127.0.0.1`. A daemon thread named `PlayerControl` runs the listener. `RuntimeControl` submits commands to the `AgentRuntime` worker, which runs `drive`, session changes, bootstrap, and gameplay in order. `bootstrap` does not change the mode. Socket `idle`, `play`, and `bootstrap` replies acknowledge queued work; direct library futures resolve after execution. See [Agent Runtime](AgentRuntime.md). The CLI starts the listener after runtime readiness; importing or starting the library alone opens no operator listener.

Send commands with `python -m cli`. The invoker and the listener share one command grammar. The invoker refuses any other line before it opens a socket. The listener answers any other line with `Unknown command.` and does not run it. The rejection does not echo the line. One command is one TCP connection: a UTF-8 line ending in newline, then a reply of an ASCII byte length, a newline, and that many UTF-8 bytes. The socket is the whole transport.

The process starts in `idle` and answers `idle`, `play`, `explore`, `provisions`, `training`, `bootstrap`, `memory`, `evidence`, `output`, `connect`, `list`, and `logon`. When `bootstrap.initial` is true in `resources/agent.yml`, startup connects the saved account whose account name matches the agent, logs on the agent's character, and runs bootstrap before this loop. That does not change the mode. The worker applies queued `idle` and `play` mode changes at exchange boundaries. A later `idle` leaves the session connected and sends no further game commands. A later `play` returns to that mode and does not bootstrap again. While the mode is `play`, the drive thread runs the step in [Play](Play.md). `bootstrap` requires a logged-on character and runs on that same thread between steps. Ctrl+C stops the process and closes the telnet session.

`connect <connection-name>` authenticates a saved connection and reports the account name and available characters. `list` prints those names. `logon <characterName>` opens telnet only when that name is in the login list. `play` waits until that logon has succeeded. A missing telnet host or port on the connection uses `resources/agent.yml`.

`explore` starts off and does not change `idle` or `play`. `explore` reports that state. `explore on` and `explore cautious` enable cautious exploration. `explore steady` enables steady exploration. `explore bold` enables bold exploration. `explore off` disables it. Cautious play scans one direction at a time, up to three rooms, before walking. Steady play sends one bare `scan` and reads the population of every adjacent direction. Either notch avoids an untraveled exit only when a mobile seen that way is already known to be aggressive. Bold play walks an untried exit without scanning. See [Play](Play.md).

`training on` asks the playing character to find the practitioner and the trainer and to use practice sessions and training sessions there. It does not change `idle` or `play`. Bare `training` reports `seeking` or `complete`, the latest practice and train counts, and which of the two rooms is already stored. `training off` cancels the request and leaves those rooms stored. A later `training on` uses the stored rooms, including after the next level and after a restarted session reloads them from the checkpoint or from `som-npc-type` plus `som-mobile-last-room`. The request completes when this level has nothing left to spend. It does not start again on its own when the character levels. See [Play](Play.md).

`provisions food` and `provisions drink` request a search for confirmed carried supplies of that type. For example, `python -m cli provisions food` queues a food search for the connected configured character; use `play` to execute it when currently idle. The command runs on the runtime worker and preserves idle/play mode. It checks inventory first, then uses the existing KM source/route/acquisition flow. It does not set hunger/thirst or consume supplies merely to finish the request. Food completes on a confirmed carried food; drink requires a confirmed nonempty carried vessel. Bare `provisions` reports `seeking` or `complete` and any wait reason. `provisions off` cancels the explicit search while ordinary hunger/thirst handling continues. Reissuing a type explicitly retries blocked attempts, including an unreadable inventory. An unavailable route or missing evidence remains a visible wait. See [Provisions](Provisions.md).

`memory` returns the current diagnostic WorkingMemory review in the control reply and does not write a file. File-path arguments are no longer accepted. The mode stays unchanged.

`output` controls gameplay text. Received telnet lines are still queued for play. `GameplayOutput` also prints them. Output is on by default and prints to the console. `output off` stops printing. `output on` resumes it. `output file` also appends to `session.txt`. `output file <path>` appends to that path. `output file off` stops the file. A line is omitted when it is the `logon` command or it carries `accountId`, `characterId`, `password`, `Authorization`, or a bearer token. The playing prompt and ordinary server text are printed.

The memory review includes the live `session`: progress, room/exit freshness, combat, last prompt, unusable-reply markers, and any pending exchange. This section is visible locally and belongs to runtime checkpoint/review state.

The memory review separates top-level learned command descriptions from `session.available_commands` and `session.commands_observed`. Restored descriptions do not grant gameplay permission; each new login checks the server list once.

The drive loop invokes bounded [evidence maintenance](EvidenceHandoff.md) while idle and after play steps. A play-to-idle transition and graceful shutdown each request a bounded flush without issuing gameplay commands. KM-dependent decisions wait for synchronization; operator mode remains visible while a failed/unsupported handoff is pending. Connection/authentication changes invalidate the old engine rather than redirecting its knowledge writes.

Bootstrap errors are explicit: incomplete collection reports its missing stages, keeps idle mode, and rejects `play` with retryable `bootstrap_incomplete` until a fresh bootstrap collects the missing input. An unsupported required KM mapping reports `blocked` with evidence IDs/kinds/reasons through the progress and error events; it does not silently count as accepted. A changed outcome is reported once, rather than repeated on every drive tick. Supported handoff work and the synchronized idle keepalive can continue while the operator inspects the retained evidence.

For a host-provided session, library `idle()` retains the agent command lease; `manual()` explicitly returns it after a clean exchange boundary. This library-only operation does not extend the socket command grammar. See [Host Sessions](HostSession.md).

## World knowledge navigation

`wk` browses the KM situation already loaded into WorldKnowledge. It returns JSON with suggested commands for opening each result and following references. It runs on the runtime worker, preserves idle/play mode, and makes no game or KM requests. The loaded snapshot can differ from later local observations or KM assertions. `logon <configured-agent-character>` loads it before replying, so `wk` works immediately without play or bootstrap. If no situation has been loaded, it reports `unavailable`; attached host sessions load during play or bootstrap initialization. An empty loaded situation reports `loaded` with zero frames.

| Command | Result |
| --- | --- |
| `wk` or `wk help` | Player, frame/assertion counts, and usage. |
| `wk root` | Open the player frame. |
| `wk frames [offset]` | List frames with indices, names, and assertion counts. |
| `wk frame <frame> [offset]` | List that frame's slots, facets, value counts, and assertion indices. |
| `wk values <frame> <assertion> [offset]` | List the assertion's typed values. |
| `wk value <frame> <assertion> <path> [offset]` | Open a value, list its nested items, or read a text chunk. |
| `wk follow <frame> <assertion> <path>` | Open the local frame named by a reference value. |

For example, `python -m cli wk root` opens the player frame. Use the returned `open` commands to reach its `som-known-command` assertion, then follow a command reference to its stored help. No KM expression is evaluated. References to frames absent from the snapshot report an error.

Frame selectors accept a zero-based index or an exact case-sensitive name, such as `*Look` or `Custom-Class`. Indices also make names containing spaces accessible. Assertion indices start at zero within the frame. Value paths use zero-based indices separated by dots: `0.1` selects item 1 inside assertion value 0. Lists retain their KM structure, so a `:seq` tag appears as item 0. Nil, an empty list, false symbols, quoted text, numbers, and frame references keep their distinct kinds. Unknown slots and own/member definitions remain browsable.

Frame, assertion, and value lists show 20 entries per page. `next` gives the next command; `next_offset` is null at the end. Scalar strings use 4,000-character chunks, with the optional offset measured in characters. List offsets count entries. Previews and labels are shortened; opening a scalar value permits reading its entire contents without exceeding the control reply limit. `back` links return to the parent. Commands have no shared navigation cursor; indices refer to the currently loaded snapshot and may change after another login reloads it.

## Selective bootstrap

Bare `bootstrap` reruns the full process. `bootstrap <branch>` refreshes one branch on the same runtime worker, preserving idle/play mode and unrelated knowledge. The CLI and listener accept one optional selector:

| Command | Refresh |
| --- | --- |
| `bootstrap commands` | Categories, available commands, and command help, in the usual bootstrap order. |
| `bootstrap categories` | Bare help index and its category enrichment. |
| `bootstrap help` | Help pages for known commands; discovers commands first if none are known. |
| `bootstrap areas` | Area catalog. |
| `bootstrap who` | Player roster. |
| `bootstrap look` | Current room, all configured room prompts, and server consider NPC discovery with a fresh roster. |
| `bootstrap items` | Fresh room observation and only the items prompt. |
| `bootstrap exits` | Fresh room observation and only the exits prompt. |
| `bootstrap mobs` | Fresh roster and room observation, the mobs prompt, and server consider NPC discovery. |

For example, run `python -m cli bootstrap areas`. Selector names are case-insensitive. Unknown selectors and extra arguments are rejected before dispatch. The library also accepts `runtime.bootstrap("areas")`.

Every refresh synchronizes the playing prompt first. Room branches may request the observed `exits` command when the fresh look omits exits. `bootstrap.defer` still suppresses every model request; missing prompts retain server evidence. Selective evidence uses `bootstrap_refresh` provenance and goes through normal handoff. A refresh preserves the full attempt's progress, required evidence, and KM completion marker. It cannot satisfy an incomplete full bootstrap or replace the full bootstrap required before first play.

## Evidence review

`evidence review` lists the first 20 queued records across current and archived sessions, including IDs, reasons, origin, command, and text previews. `evidence review <offset>` lists the next page; the JSON reply includes `next_offset`. `evidence review <stream-id:sequence>` returns full frame text, parsed evidence, and raw source records. An ID can also inspect a previously discarded item.

Detail follows source references through semantic records to the original server replies, preserving source order and including each source once. Room model records capture only room enrichment, without the unrelated command/help catalog. For older records, detail omits that duplicate catalog and reports its entry count in `omitted_payload_fields`; the checkpoint journal remains unchanged. Room `applied_fields` identifies the fields actually accepted: the look model enriches items only. Its proposed room name, description, exits, and being classifications cannot overwrite the server observation or roster. A listing preview is limited to three entries of 200 characters each; open its ID to inspect full text.

`evidence discard <stream-id:sequence>` dismisses one review item; `evidence discard all` dismisses all currently active review items across those sessions. Only queued evidence can be discarded. The journal and disposition audit remain checkpointed; the commands do not retract KM assertions or change KM acceptance receipts. Commands use the existing CLI/socket grammar and runtime worker queue, so queue changes are serialized with observation and handoff. Mode stays unchanged.

Healer/background notifications, incomplete unsolicited frames, and indeterminate observations enter review. Unsupported/partial mapping plans are moved out of automatic handoff before any new expressions from that plan are sent. Existing blocked receipts migrate into review. Supported work continues. Review-only maintenance does not repeatedly open empty KM batches. Unresolved transferable review items gate dependent queries until explicitly discarded; raw background notifications do not. Discarded required bootstrap evidence still blocks the completion marker, with its reason visible. A fresh bootstrap or a controlled mapping repair is needed to establish that missing acceptance.
