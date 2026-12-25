# Agent Runtime

`AgentRuntime(agent_name, config, *, credentials_provider=None, authenticated_context=None, host_session=None)` is the public owner of one agent's background worker. It is exported from `som_agentic_player`, together with frozen `RuntimeStatus`, `RuntimeEvent`, and `RuntimeResult` values. Its internal `RuntimeSession` owns the agent registry, KM player, account/telnet session, working memory, gameplay engine, output filter, and runtime persistence. Game sockets remain in `net`; neither runtime class configures logging or opens the operator listener.

Construction only records configuration and creates in-memory synchronization objects. The caller explicitly starts network access and checkpoint loading with `start()`. Configuration supports YAML, nested mappings, or Python values. A password provider or existing authenticated context can replace the saved-connection catalog. See [Configuration](Configuration.md) for shared validation, explicit path resolution, and source precedence. A `HostSession` can also supply an existing logged-on game connection. See [Host Sessions](HostSession.md) for receive ordering, command ownership, and closing policy.

## Lifecycle

`start()` returns a `Future[None]` immediately. The worker loads the enabled agent from the service, ensures its KM player, prepares the selected authentication source and an optional validated checkpoint, and attempts initial bootstrap when configured. Readiness resolves after that attempt; it does not guarantee that bootstrap evidence has been accepted. A failed initial login or a bootstrap attempt that returns without an engine leaves a running idle runtime for operator retry.

Initial-bootstrap exception handling depends on the authentication source. With `credentials_provider` or `authenticated_context`, `RuntimeOperationError` from connection, logon, or the initial play/bootstrap path is reported and leaves the runtime idle; readiness can still succeed. The saved-profile and `HostSession` paths do not catch that exception around initial bootstrap. Uncaught bootstrap exceptions, dependency-startup failures, and checkpoint-restoration failures fail startup and remain available through the readiness future. A corrupt checkpoint is left intact.

Calling `start()` again while starting or running returns the same readiness future. Each runtime is single-use: create a new instance after stop or failure. States are `created`, `starting`, `running`, `stopping`, `stopped`, and `failed`. `status()` returns a frozen snapshot containing the agent name, lifecycle state, operator mode, logged-on state, safe error classification, dropped-event count, and command owner. Session fields are captured at worker boundaries.

`request_stop()` returns immediately and rejects new requests. It also works before startup. A running command or startup request finishes before the worker observes the stop; existing HTTP/telnet deadlines still apply. This extraction does not interrupt an in-flight blocking request. `join(timeout)` returns `None` while work remains and a frozen `RuntimeResult` after cleanup. `join()` without a timeout waits; a UI should use a finite timeout or zero. The worker cannot join itself. Hosts must stop and join their runtime when closing.

The result has `exit_code` (zero for clean termination), an optional error classification, and independent cleanup-error descriptions. Shutdown attempts bounded evidence maintenance and persistence before stopping control and closing output and the game session. Every cleanup operation is attempted even if an earlier one fails. A checkpoint attempt still runs if engine maintenance fails. Assertion acceptance, KM export, and local checkpoint success remain separate outcomes in the final memory review. Shutdown issues no gameplay commands.

## Operations

`provisions(kind="")` submits `provisions [food|drink|off]` through the same worker queue as the CLI. Its future reports the request update, with type/status/reason under `result.data["provisions"]`; acquisition completes later during play. Bare calls report status. The operation preserves idle/play and manual host ownership, and a queued manual-host request is applied when play/bootstrap next takes control. See [Operator Control](OperatorControl.md).

`training(verb="")` submits `training [on|off]` the same way. Its future reports status, practice and train counts, stored room ids, and reason under `result.data["training"]`. Spending happens later during play. A manual host keeps the request until play or bootstrap takes control.

| Method | Completion |
| --- | --- |
| `connect(connection_name=None)` | Authenticate the service-defined agent through the injected source or matching saved profile; an explicit name selects a saved profile. |
| `logon(character_name)` | Telnet logon was sent and, when the account and character match the configured agent, the player's KM situation was loaded before the future resolved. |
| `play()` | Login binding and any required bootstrap attempt/command verification returned, then mode became play. Bootstrap evidence acceptance may still be pending or blocked; an incomplete bootstrap raises `bootstrap_incomplete`. |
| `idle()` | Mode became idle; no subsequent gameplay step starts until another play request. |
| `bootstrap(branch="")` | A forced full bootstrap or selected refresh returned. The result can still report incomplete, pending, or blocked bootstrap evidence. Mode is preserved unless an incomplete-bootstrap report switches it to idle. |
| `manual()` | For a host session, drain and release a clean command lease to the host without disconnecting. |
| `memory_review()` | A detached review was copied at a worker boundary. After termination, the final review remains available. |
| `submit(command)` | The equivalent operation from the existing control grammar completed. |

`logon()` loads the configured player's situation without consuming the pending login prompt or starting gameplay. The snapshot is available to `wk` while idle and can be reused by play/bootstrap. A failed KM read raises retryable `knowledge_load_failed`; the game connection remains logged on and idle, and knowledge from the previous login is not exposed. Logging on another authenticated character does not load the configured player's situation. See [Authentication And Telnet](Authentication.md).

`bootstrap(branch="")` accepts `commands`, `categories`, `help`, `areas`, `who`, `look`, `items`, `exits`, and `mobs`; an empty branch forces a full bootstrap. Selective refresh preserves unrelated knowledge and full-bootstrap progress and does not assert full completion. A selective refresh before full initialization does not let the next play skip required full bootstrap or command verification. See [First Login Knowledge](Bootstrap.md).

Completion of a play/bootstrap operation means its worker request returned. Inspect `result.data["bootstrap"]["status"]` separately for bootstrap progress: `awaiting_acceptance` and `blocked` can accompany a successful operation. A full-bootstrap request can also return successfully with `incomplete`; reporting that state switches the operator mode to idle. A play request rejects `incomplete` with retryable `bootstrap_incomplete`. Later maintenance can advance evidence acceptance independently of the resolved operation future; use bootstrap-progress events or a fresh memory review for subsequent changes.

Control operations return `RuntimeOperationFuture` objects with read-only `request_id`, `operation`, and `accepted` properties. Queue acceptance is not completion. Only a successfully resolved future yields a `RuntimeOperationResult`: its state is `completed`, its request ID and operation identify the request, its `message` supports the CLI, and its immutable `data` supplies structured status, character lists/selection, bootstrap, output, and persistence information as appropriate. `memory_review()` still resolves to a detached dictionary. Results and events offer `to_json()` for mutable JSON-compatible exports.

Failures raise `RuntimeOperationError` with `code`, `operation`, `request_id`, and `retryable`. Codes include `invalid_command`, `runtime_unavailable`, `queue_full`, `runtime_stopped`, `not_authenticated`, `not_logged_on`, `connection_not_found`, `credentials_required`, `authentication_failed`, `character_unavailable`, `logon_failed`, `knowledge_load_failed`, `bootstrap_incomplete`, `identity_mismatch`, `unsupported_operation`, `host_managed_login`, `host_managed_transcript`, `session_busy`, `output_failed`, and `execution_failed`. Expected preconditions and handoff refusals do not terminate the worker. Unexpected execution failures fail the operation with a sanitized error and stop the runtime. Startup readiness retains the exception behavior described above. Queued cancellation uses the standard future cancellation exception.

For example, a UI can retain a handle and poll it without blocking:

```python
operation = runtime.play()
request_id = operation.request_id
# operation.accepted means queued, not finished.
# Later, on a host update:
if operation.done() and not operation.cancelled():
    try:
        result = operation.result()
        mode = result.data["status"]["mode"]
    except RuntimeOperationError as error:
        show_operation_error(error.code, retryable=error.retryable)
```

All requests run on the same worker as bootstrap, gameplay, and maintenance. Connect/logon first pause gameplay and flush existing state; replacing authentication or the game connection invalidates the engine and its exporter. The next play binds the new login. A queued operation can be cancelled with its future before execution. Requests not executed before termination receive an exception or remain cancelled. Futures may invoke callbacks on the worker that completes them; UI code should marshal callbacks to its own thread or poll completion.

## Events and limits

`poll_events(max_events=100)` drains frozen events with a monotonic `sequence`, `kind`, `message`, optional `request_id`, `operation`, `code`, and immutable structured `data`. `operation_accepted` is recorded before the worker can start the request. It is followed by `operation_started` and `operation_completed` or `operation_failed`, or by `operation_cancelled` if cancelled before execution. A request that never entered the queue emits `operation_rejected` and has `accepted=False`. A queued request rejected during shutdown keeps its identity and receives `runtime_stopped`.

Status, bootstrap-progress, and persistence events contain snapshots so the UI need not parse their messages. Bootstrap progress includes the attempt, stage flags, status, and required-record count. Persistence reports KM export and local checkpoint outcomes independently, including checkpoint-write counts and safe error classifications. The shutdown result retains a final immutable persistence snapshot independently of event draining. Unbounded raw exceptions, credentials, and full command arguments are not included in operation events.

The request queue holds 128 pending operations, with at most 16 processed per drive iteration. The event buffer holds 1,024 events and drops the oldest on overflow; status exposes the drop count. Futures, results, final memory reviews, and terminal runtime status remain available independently of this buffer. Gameplay input and the evidence journal do not share the event buffer. Runtime-owned connections retain their existing gameplay events for standalone rendering; host-provided sessions use their normal human-player transcript and do not mirror gameplay text into events.

## Standalone adapter

`main.run_agent` starts the same runtime, polls events for console output, and creates the existing `ControlServer` after readiness when `control.enabled` is true (the YAML default). `RuntimeControl` translates socket commands to worker requests. Socket `idle`, `play`, and `bootstrap` replies acknowledge queued work promptly, preserving the existing CLI's short reply timeout; they do not report operation completion. Direct library futures return structured completion results. The socket adapter renders their `message` or a typed error as the existing text reply. Other socket commands wait for their serialized reply. Ctrl+C requests runtime shutdown, waits for cleanup, then closes the listener. CLI argument parsing, exit codes, and logging handlers remain in `main`.

Run `.venv/Scripts/python.exe -m unittest tests.TestAgentRuntime tests.TestRuntimeSessionCleanup tests.TestRuntimeCli tests.test_package_imports tests.TestHostRuntime tests.TestLogonKnowledge tests.TestRuntimeOperations` for lifecycle, adapter, failure, queue, import, host ownership, selective bootstrap, logon knowledge, and operation-result checks without live services.
