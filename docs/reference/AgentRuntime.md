# Agent Runtime

`AgentRuntime(agent_name, config)` is the public owner of one agent's background worker. It is exported from `som_agentic_player`, together with frozen `RuntimeStatus`, `RuntimeEvent`, and `RuntimeResult` values. Its internal `RuntimeSession` owns the agent registry, KM player, account/telnet session, working memory, gameplay engine, output filter, and runtime persistence. Game sockets remain in `net`; neither runtime class configures logging or opens the operator listener.

Construction only records configuration and creates in-memory synchronization objects. The caller explicitly starts network access and checkpoint loading with `start()`. Configuration still uses `AgentConfig` and the existing saved-connection catalog; programmatic configuration and host-provided transports are later integration steps.

## Lifecycle

`start()` returns a `Future[None]` immediately. The worker loads the enabled agent from the service, ensures its KM player, loads saved connections and an optional validated checkpoint, and attempts initial bootstrap when configured. Readiness resolves after that attempt. As before, a failed initial login leaves a running idle runtime for operator retry; an exception during bootstrap, dependency startup, or checkpoint restoration fails startup. The original startup exception is available through the readiness future. A corrupt checkpoint is left intact.

Calling `start()` again while starting or running returns the same readiness future. Each runtime is single-use: create a new instance after stop or failure. States are `created`, `starting`, `running`, `stopping`, `stopped`, and `failed`. `status()` returns a frozen snapshot containing the agent name, lifecycle state, operator mode, logged-on state, safe error classification, and dropped-event count. Session fields are captured at worker boundaries.

`request_stop()` returns immediately and rejects new requests. It also works before startup. A running command or startup request finishes before the worker observes the stop; existing HTTP/telnet deadlines still apply. This extraction does not interrupt an in-flight blocking request. `join(timeout)` returns `None` while work remains and a frozen `RuntimeResult` after cleanup. `join()` without a timeout waits; a UI should use a finite timeout or zero. The worker cannot join itself. Hosts must stop and join their runtime when closing.

The result has `exit_code` (zero for clean termination), an optional error classification, and independent cleanup-error descriptions. Shutdown attempts bounded evidence maintenance and persistence before stopping control and closing output and the game session. Every cleanup operation is attempted even if an earlier one fails. A checkpoint attempt still runs if engine maintenance fails. Assertion acceptance, KM export, and local checkpoint success remain separate outcomes in the final memory review. Shutdown issues no gameplay commands.

## Operations

| Method | Completion |
| --- | --- |
| `connect(connection_name)` | Saved-account authentication completed. |
| `logon(character_name)` | The requested authenticated character's telnet logon was sent. |
| `play()` | Login binding and any required bootstrap/command verification completed, then mode became play. |
| `idle()` | Mode became idle; no subsequent gameplay step starts until another play request. |
| `bootstrap()` | Forced bootstrap completed; operator mode stays unchanged. |
| `memory_review()` | A detached review was copied at a worker boundary. After termination, the final review remains available. |
| `submit(command)` | The equivalent operation from the existing control grammar completed. |

Control operations return `Future[str]` containing existing human-readable control replies, including precondition refusals. `memory_review()` returns `Future[dict]`. Startup and execution exceptions propagate through futures. An execution exception also fails the runtime and triggers cleanup. Invalid grammar, unavailable-runtime requests, and queue exhaustion return failed futures without executing the operation. Missing or disabled agents still raise during startup.

All requests run on the same worker as bootstrap, gameplay, and maintenance. Connect/logon first pause gameplay and flush existing state; replacing authentication or the game connection invalidates the engine and its exporter. The next play binds the new login. A queued operation can be cancelled with its future before execution. Requests not executed before termination receive an exception or remain cancelled. Futures may invoke callbacks on the worker that completes them; UI code should marshal callbacks to its own thread or poll completion.

## Events and limits

`poll_events(max_events=100)` drains a bounded list of frozen events. Events have a monotonic `sequence`, a `kind`, and a `message`. Kinds include `ready`, `status`, `info`, `gameplay`, `error`, and `stopped`. Gameplay output passes through the existing authentication filter before reaching this buffer, and event publication filters authentication-bearing text as well. No host callbacks execute on the telnet receive thread.

The request queue holds 128 pending operations. Each drive iteration handles at most 16 requests before returning to gameplay and maintenance. The display-event buffer holds 1,024 events and drops the oldest on overflow; status exposes the cumulative drop count. This display buffer is separate from the telnet input queue and the evidence journal. Dropped display events do not remove gameplay evidence. Terminal state and results remain available independently of event draining.

## Standalone adapter

`main.run_agent` starts the same runtime, polls events for console output, and creates the existing `ControlServer` after readiness. `RuntimeControl` translates socket commands to worker requests. Socket `idle`, `play`, and `bootstrap` replies acknowledge queued work promptly, preserving the existing CLI's short reply timeout; they do not report operation completion. Direct library futures do report completion. Other socket commands wait for their serialized reply. Ctrl+C requests runtime shutdown, waits for cleanup, then closes the listener. CLI argument parsing, exit codes, and logging handlers remain in `main`.

Run `python -m unittest tests.TestAgentRuntime tests.TestRuntimeSessionCleanup tests.TestRuntimeCli tests.test_package_imports` for lifecycle, adapter, failure, queue, and import checks without live services.
