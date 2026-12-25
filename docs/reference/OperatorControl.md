# Operator Control

Use `som-agentic-control` or `python -m som_agentic_player.cli` to send one operator command. The source checkout also supports `python -m cli`. The standalone runtime starts the listener when it reaches `running` and `control.enabled` is true. The default address is `127.0.0.1:9711`. Use `--port` to match a different configured port. Embedded callers use runtime futures or their own adapter. See [Configuration](Configuration.md) and [Agent Runtime](AgentRuntime.md).

The CLI and listener share a command allowlist. Unknown commands receive `Unknown command.` without echoing the input. The CLI rejects unknown commands before opening a socket. Each connection carries one newline-terminated UTF-8 request of up to 1,024 bytes, followed by a reply with an ASCII byte count, newline, and up to 262,144 UTF-8 bytes. Replies longer than that are truncated at the byte limit.

## Session and gameplay commands

| Command | Effect |
| --- | --- |
| `connect <profile>` | Authenticates the saved account and reports its available characters. |
| `list` | Lists characters from the authenticated account. |
| `logon <character>` | Opens telnet for a listed character. The configured agent's logon also loads the retained KM situation for `wk`. A KM read failure is retryable and leaves the connection idle. |
| `play` | Binds the configured login and runs any needed bootstrap or command verification before entering play. |
| `idle` | Stops later gameplay steps while keeping the connection. Bounded maintenance continues and may send a synchronized keepalive. |
| `explore [on\|off\|cautious\|steady\|bold]` | Shows or sets exploration. The default is off. `on` selects cautious per-direction scanning, steady uses a bare scan, and bold walks without scanning. |
| `provisions [food\|drink\|off]` | Shows, requests, retries, or cancels an explicit supply search. It completes on confirmed carried food or a nonempty carried vessel. Ordinary needs handling continues after cancellation. |
| `training [on\|off]` | Shows, starts, or cancels practice/training. The request uses confirmed service rooms and completes when there is nothing left to spend at the current level. Cancellation keeps the known rooms. |
| `memory` | Returns a WorkingMemory review with live state, pending action, learned descriptions, and separately observed command availability. |
| `output [on\|off\|file [off\|path]]` | Shows or sets gameplay output. `file` appends to `session.txt` or the supplied path. `file off` closes the file. `output off` pauses console and file output while telnet input remains available to the runtime. Authentication lines are filtered. |

Requests run on the runtime worker. Socket `idle`, `play`, and `bootstrap` return an acknowledgment if the operation is still pending, or the result/error if it has already settled. Other commands wait for a reply. Direct library futures expose execution results. Provision and training requests preserve the mode and run during play. In an embedded host session, `idle()` retains the lease, and library `manual()` explicitly returns it. See [Play](Play.md), [Provisions](Provisions.md), [Authentication](Authentication.md), and [Host Sessions](HostSession.md).

## Selective bootstrap

Bare `bootstrap` forces full recollection. `bootstrap <branch>` requires a logged-on agent and refreshes the selected data at a playing prompt. Selectors are case-insensitive.

| Branch | Refresh |
| --- | --- |
| `commands` | Command availability and help. Categories are collected in the model-enriched path. |
| `categories`, `help` | Bare help index, or individual help pages. The help branch discovers commands if it has no names to use. |
| `areas`, `who` | Area catalog or player roster. |
| `look`, `items`, `exits`, `mobs` | Fresh room observation. Look uses all available room prompts, while the others select the named prompt. Look and mobs can also refresh the roster and run nonplayer discovery. |

Selective refresh preserves unrelated knowledge and full-attempt progress. `bootstrap.defer` suppresses model calls. Full collection can return while KM acceptance is still pending or blocked. An incomplete report switches to idle, and `play` encountering that status returns retryable `bootstrap_incomplete`. See [Bootstrap](Bootstrap.md).

## World knowledge navigation

`wk` browses the retained situation already loaded on the worker. It makes no game or KM requests. Until a configured-character logon or host-session initialization loads a situation, it reports `unavailable`.

| Command | Result |
| --- | --- |
| `wk [help]` | Player, frame and assertion counts, and usage. |
| `wk root` | Open the player frame. |
| `wk frames [offset]` | Page through frames. |
| `wk frame <frame> [offset]` | List assertions with slots, facets, and value counts. |
| `wk values <frame> <assertion> [offset]` | Page through typed values. |
| `wk value <frame> <assertion> <path> [offset]` | Open a value, its nested items, or a text chunk. |
| `wk follow <frame> <assertion> <path>` | Open the referenced frame if it exists in the snapshot. |

Use a zero-based frame index or exact case-sensitive name. Assertion indices are frame-local. A path such as `0.1` selects item 1 inside value 0. Lists preserve their KM tags. Lists page in groups of 20 and scalar text in 4,000-character chunks. Follow the returned `open`, `next`, and `back` commands. Indices refer to the current snapshot and can change on reload. See [World Knowledge](WorldKnowledge.md).

## Evidence review

- `evidence review [offset]` lists 20 active review items from current and archived sessions with IDs, reasons, previews, and a next offset when available.
- `evidence review <stream-id:sequence>` opens the record and its source chain, including discarded items. Room model details expose applied fields and omit duplicated command metadata from older records.
- `evidence discard <stream-id:sequence>` and `evidence discard all` dismiss active review items while preserving the journal and disposition. Discard removes the active query gate while leaving KM acceptance and required bootstrap evidence unresolved.

Unsupported or partial mappings move to review before further assertions from that record. Background notices can stay reviewable without gating queries. Supported work continues in bounded maintenance. See [Evidence Handoff](EvidenceHandoff.md).
