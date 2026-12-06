# Host-provided game sessions

The default `AgentRuntime` arrangement still owns authentication and the telnet connection. A UI that already owns a logged-on connection can instead construct a `HostSession` and pass it as `host_session=`. This adapter never reads the UI's socket or calls its `poll_line`. It accepts decoded lines pushed by the host's single receiver and supplies a separate ordered queue to `CommandChannel`.

## Attach an existing playing connection

```python
from som_agentic_player import AgentConfig, AgentRuntime, AuthenticatedContext, HostSession

authentication = AuthenticatedContext.from_json(login_body, auth_base_url=auth_url, jwt_token=authorization_header)
session = HostSession(authentication, character_name, telnet_host=game_host, telnet_port=game_port, send_line=submit_game_command)
config = AgentConfig(auth_base_url=auth_url, login_path="/api/auth/login", telnet_host=game_host, telnet_port=game_port, defer_bootstrap=True)
runtime = AgentRuntime(agent_name, config, host_session=session)
ready = runtime.start()
```

The host must already have authenticated and sent the character logon. The runtime validates the copied account and character identity against the enabled agent document and checks the auth service and game endpoint against configuration. It opens no second game socket, performs no password login, and sends no second `logon` line. `credentials_provider` and `authenticated_context` cannot accompany `host_session`: the adapter supplies that authentication. Saved connections are not read.

The adapter is tied to one login and physical connection. Its identity and endpoint properties are read-only, authentication is copied, and each agent control lease has a new generation. Changing account, character, deployment, or the underlying connection requires a new adapter and runtime. Mutating the original login object does not redirect an existing binding.

The `send_line` callback receives a command without a line ending and may run on the runtime worker or the host's manual-input thread. It must be thread-safe and preserve send order; a host framework that requires main-thread writes can enqueue them for its own ordered sender. It must report send failure by raising. The host remains responsible for telnet decoding and the existing WILL/DONT and DO/WONT negotiation contract.

## Normal human-player transcript

The host keeps its existing transcript and rendering behavior for both typed commands and received server text. Supply the host's normal command-submission function as `send_line`, including its usual local echo, formatting, and ordered socket write. Both `session.send_manual(command)` and agent commands call that same function. If the UI needs main-thread access, that function must marshal the complete normal submission onto the host's ordered UI queue. It must not call `session.send_manual` recursively.

The host's sole receiver continues displaying incoming text normally and gives a copy of each decoded logical line to the agent:

```python
def poll_game_connection():
    while True:
        line = ui_telnet.poll_line()
        if line is None:
            break
        append_scrollback(line)  # The existing human-player receive/render path.
        session.feed_line(line)  # Agent observation; this does not display anything.
```

Feed each line exactly once, in wire order, including playing prompts without a trailing newline. `feed_line` accepts one decoded line without CR/LF, rather than byte fragments or multiline blocks. `CommandChannel` builds prompt frames and handles paging and replacement replies. The agent's private observation queue does not consume the host's receiver or transcript and does not drop replies while the agent owns the connection.

`HostSession` provides no display queue and publishes no duplicate gameplay text into runtime events. The host's normal transcript remains the only gameplay display. Runtime events describe operations, bootstrap progress, persistence, and diagnostics separately from that transcript.

During manual control the adapter tracks the latest prompt and pending exchange. On takeover it seeds the agent queue with that observed prompt; earlier manual output is not credited as fresh agent evidence. Bootstrap or verified-command restoration establishes a new live binding, with observations refreshed before decisions use them.

## Command ownership and handoff

Route every manual command through `session.send_manual(command)`. Calling the raw sender independently bypasses the ownership contract. The adapter serializes writes and refuses manual commands while the runtime owns the lease. A manual command in progress also blocks takeover until its playing prompt arrives. Pager and replacement replies may continue their current exchange.

| Operation | Ownership and completion |
| --- | --- |
| `runtime.start()` | Attaches exclusively, leaving command ownership manual unless initial bootstrap takes it. |
| `runtime.play()` | Acquires a clean command boundary, binds a new lease, verifies/bootstrap-refreshes observations, then enters play. |
| `runtime.bootstrap()` | Acquires when necessary and refreshes the world; operator mode stays unchanged. |
| `runtime.idle()` | Stops later gameplay steps while retaining the runtime's command lease. |
| `runtime.manual()` | Queues behind the current step, folds received frames without choosing another action, flushes bounded maintenance, and releases a clean lease. |

Wait for the manual future to complete before enabling host command entry. An incomplete reply or partial asynchronous frame raises `RuntimeOperationError` with `code="session_busy"` through the operation future and keeps the runtime alive in idle mode with its lease intact. Retry after the remaining prompt arrives. These handoff requests use the runtime worker queue; they are not additions to the socket CLI grammar.

Successful handoff invalidates live room/presence freshness, current command availability, and the inference request. It drops the engine/exporter and permanently invalidates the previous client's generation. On the next takeover, the account receives a new session wrapper, and the existing `SessionBinding` checks archive the old live session before a new binding activates. Old bindings cannot regain command or KM-write authority when the same connection is reused.

`session.status()` returns a frozen `HostSessionStatus`: physical connected state, owner (`manual`, `runtime`, `blocked`, or `disconnected`), whether a runtime is attached, prompt-boundary state, and pending gameplay-line count. `runtime.status().command_owner` exposes the owner captured at a worker boundary.

## Disconnect, failure, and closing

The sole receiver calls `session.disconnected()` when the host connection drops. This immediately revokes every client lease and wakes subsequent runtime polling through the disconnected state. A disconnected adapter cannot accept another stream. Runtime shutdown and existing binding guards prevent later gameplay or scoped knowledge writes through that lease.

`close_on_stop=False` is the default. Runtime cleanup detaches without calling the host's close callback or sending `quit`. To explicitly transfer physical close responsibility, supply both `close=ui_telnet.close` and `close_on_stop=True`; cleanup calls it once after successfully attaching, including partial-startup failure. A failed validation or conflicting attachment does not close a connection the runtime never claimed. A single adapter cannot attach to two runtimes simultaneously.

Shutdown folds available agent frames and retains interrupted actions in the normal final review/checkpoint. An uncertain send, incomplete exchange, or unread partial frame leaves borrowed command ownership `blocked` rather than silently enabling manual commands. The host may explicitly call `session.recover_manual()` after the runtime has detached and a fresh completing prompt has arrived. This acknowledges the late boundary and discards the detached adapter backlog; it does not mark the agent's pending action successful, replay its command, or grant authority to its old binding. If no safe prompt arrives, the host closes/reconnects and supplies a new adapter.

Run `python -m unittest tests.TestHostSession tests.TestHostRuntime tests.test_prompt_frames tests.test_command_channel` for socket-free adapter, ownership, handoff, framing, failure, and recovery checks.
