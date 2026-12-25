# Host-provided game sessions

Use `HostSession` to give `AgentRuntime` access to a game connection the host already authenticated and logged on. The host retains the socket and its sole receiver. The adapter copies authentication, tracks command ownership, and provides an ordered input queue for the runtime.

## Attach and feed the connection

```python
from som_agentic_player import AgentConfig, AgentRuntime, AuthenticatedContext, HostSession

authentication = AuthenticatedContext.from_json(login_body, auth_base_url=auth_url, jwt_token=authorization_header)
session = HostSession(authentication, character_name, telnet_host=game_host, telnet_port=game_port, send_line=submit_game_command)
config = AgentConfig(auth_base_url=auth_url, login_path="/api/auth/login", telnet_host=game_host, telnet_port=game_port, defer_bootstrap=True)
runtime = AgentRuntime(agent_name, config, host_session=session)
ready = runtime.start()
```

Startup validates the copied account, auth service, character name and ID, and telnet endpoint against the enabled agent and runtime configuration. Pass `host_session` as the sole injected authentication source. Startup uses that login directly and attaches exclusively. A new login or physical connection requires a new adapter and runtime. See [Authentication](Authentication.md).

The host handles telnet decoding and negotiation. Render each incoming logical line through the normal transcript and feed it once, in wire order, to `session.feed_line(line)`, including playing prompts. Pass strings without CR or LF. While the host owns command entry, the adapter tracks the prompt boundary. On takeover it seeds the agent queue with the latest prompt, so earlier manual output stays in the host transcript. `CommandChannel` handles agent prompt framing, paging, and replacement replies.

Both manual and agent commands use the host's `send_line` callback. Use the normal submission path for local echo and ordered writes, and route host command entry through `session.send_manual(command)`. The callback receives a single line without a terminator, must be thread-safe, and must raise on send failure. If the UI uses an ordered sender on another thread, preserve that ordering and make sure failures in sending reach the callback. Runtime gameplay events leave transcript rendering to the host. The runtime rejects `output` requests with `host_managed_transcript`, and named connect and logon requests with `host_managed_login`. Parameterless `runtime.connect()` reports the existing attachment.

## Command ownership

| Operation | Effect |
| --- | --- |
| `start()` | Attaches with manual ownership unless configured initial bootstrap acquires the lease. |
| `play()` | Takes control at a clean playing prompt, loads the retained KM situation as needed, and verifies commands or runs bootstrap before entering play. |
| `bootstrap(branch="")` | Takes control when needed and runs full or selective collection. An incomplete bootstrap report can switch the mode to idle. |
| `idle()` | Stops gameplay steps and retains the runtime lease. |
| `manual()` | Switches to idle, drains received frames, attempts bounded maintenance, and releases at a clean boundary. |

A pending manual exchange or partial frame can delay takeover. Pager and replacement continuations belong to the current writer. A busy takeover or release surfaces as retryable `session_busy` on the operation future. A refused release leaves the runtime idle with its lease. Wait for successful `manual()` completion before enabling host command entry. Mode and bootstrap evidence status are separate from ownership. See [Agent Runtime](AgentRuntime.md).

Successful release invalidates room and presence freshness, command availability, live wealth and provision balances, and active inference. It drops the engine and exporter. A new lease uses a new transport generation and session binding. `session.status()` exposes `connected`, `owner` (`manual`, `runtime`, `blocked`, or `disconnected`), `attached`, `at_prompt`, and `pending_lines`. Handoff also checks queued input and uncertainty, so `at_prompt` alone is insufficient. `runtime.status().command_owner` reports the worker's last snapshot.

## Disconnect and recovery

Call `session.disconnected()` when the socket drops. It immediately revokes command authority, and the runtime stops when it observes the disconnect. Finish runtime shutdown with `request_stop()` and `join()`.

Cleanup detaches a borrowed socket by default. Set `close_on_stop=True` and supply a thread-safe `close` callback to have the runtime close it once after a successful attachment, including partial-startup failure. Validation or attachment failure leaves ownership with the original controller.

Shutdown folds available frames and preserves interrupted actions for review. An uncertain send, unfinished exchange, or unread frame can leave ownership blocked. After detach, `session.recover_manual()` requires a connected, blocked adapter at a completed prompt boundary. A send failure specifically requires a prompt observed after the failure. Recovery clears the detached input queue and restores manual ownership. The old action stays uncertain and its lease stays invalid. If the host cannot reach a clean boundary, reconnect with a new adapter.

Run `python -m unittest tests.TestHostSession tests.TestHostRuntime tests.test_prompt_frames tests.test_command_channel` for socket-free ownership, framing, and recovery checks.
