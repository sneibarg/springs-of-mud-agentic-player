# Configuration

`AgentConfig.load(path)` reads YAML, `AgentConfig.from_mapping(data, base_directory=...)` accepts the same nested sections, and `AgentConfig(...)` accepts Python fields directly. All three share validation. Constructing the config or runtime leaves startup I/O to `AgentRuntime.start()`. See [Agent Runtime](AgentRuntime.md).

## Settings and defaults

| YAML or mapping keys | Behavior and defaults |
| --- | --- |
| `auth.base_url`, `auth.login_path` | Required. The login path must start with `/`. A saved profile can override the auth base with its `server_url`. |
| `telnet.host`, `telnet.port`, `telnet.replace_existing` | `localhost`, `6969`, and `Y`. A saved profile can override host and port independently. The replacement policy accepts `Y` or `N`, ignoring case. |
| `api.base_url`, `api.agents_path`, `api.prompts_path` | `http://dragon:9080`, `/api/v1/agents`, and `/api/v1/agent-prompts`. Runtime agent and prompt documents come from this service. |
| `ollama.base_url`, `ollama.path` | `http://localhost:9081` and `/ollama/completions`. |
| `km.base_url`, `km.*_path` | An omitted, null, or empty base uses `ollama.base_url`. The `query_path`, `assertions_path`, `baseline_path`, and `players_path` defaults are `/km/query`, `/km/assertions`, `/km/baseline`, and `/km/players`. |
| `bootstrap.initial`, `bootstrap.defer` | Both default to `false`. The checked-in `resources/agent.yml` sets both to `true`, so it attempts initialization at startup and skips Ollama enrichment. |
| `control.enabled`, `control.host`, `control.port` | `true`, `127.0.0.1`, and `9711`. `localhost` normalizes to `127.0.0.1`. Only the standalone CLI opens the operator listener. |
| `goal` | Omit or set to null for no level goal. A goal requires an integer `level` of at least 1. `kind` defaults to `level`, `risk` to `steady` (`cautious` and `bold` also work), and `minutes` to 0 for an open budget. Direct Python construction uses a `LevelGoal` value. |

Service bases require HTTP(S) URLs without embedded credentials, query strings, fragments, or whitespace. API, Ollama, and KM paths gain a leading slash if they lack one. Telnet and control ports accept integers or numeric strings from 1 through 65535. Bootstrap and listener flags require booleans.

## Local files

| Key | Default when loading YAML |
| --- | --- |
| `collection.path` | `resources/collections/SOMDB.Agents.json`, the test fixture. `collection.database` and `collection.name` are fixed at `SOMDB` and `Agents`. |
| `connections.path` | `resources/connections.json` |
| `runtime.checkpoint_directory` | `state/checkpoints` |

Direct Python and mapping construction default these paths to `None`. YAML accepts explicit `null` to clear a path instead of applying its default. YAML resolves relative paths against the configuration file's directory, or its parent when that directory is named `resources`. Programmatic relative paths require an explicit absolute `base_directory`. Empty paths and Windows drive-relative paths are rejected. KM handoff and player export remain available with local checkpoints disabled. See [Runtime Persistence](RuntimePersistence.md).

## Embedded authentication

```python
from som_agentic_player import AgentConfig, AgentRuntime

config = AgentConfig(auth_base_url="http://dragon:8169", login_path="/api/auth/login")
runtime = AgentRuntime("Agent Janky", config, credentials_provider=credential_store.password_for)
ready = runtime.start()
```

Choose one of `credentials_provider`, `authenticated_context`, or `host_session`. Each bypasses the saved catalog. The worker calls the provider with the service-defined account name. An authenticated context supplies copied REST authentication for the matching account and service. A HostSession also supplies the existing game connection.

With no injected source, parameterless `runtime.connect()` selects the first saved profile matching the agent's account. With a provider or context, it uses that source. Named `connect` requires a loaded saved catalog. The enabled agent document determines the account and character used for initial bootstrap. See [Authentication](Authentication.md) and [Host Sessions](HostSession.md).

The standalone CLI configures logging and renders events. Embedded hosts drain runtime events themselves. Bootstrap can add an INFO console handler to the package logger when no suitable handler exists.
