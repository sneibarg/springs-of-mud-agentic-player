# Configuration

`AgentConfig` supports YAML, nested mappings, and direct Python construction. All three routes use the same constructor validation and normalization. They require `auth_base_url` and `login_path` (the mapping/YAML keys are `auth.base_url` and `auth.login_path`). Runtime construction remains free of network access and file creation.

## Programmatic configuration

```python
from som_agentic_player import AgentConfig, AgentRuntime

config = AgentConfig(auth_base_url="http://dragon:8169", login_path="/api/auth/login", api_base_url="http://dragon:9080", telnet_host="localhost", telnet_port=6969, initial_bootstrap=True)
runtime = AgentRuntime("Agent Janky", config, credentials_provider=credential_store.password_for)
ready = runtime.start()
```

`credential_store.password_for` is a host-supplied callable taking the agent document's account name and returning its password. The runtime calls it on its worker when connecting, including initial bootstrap. It does not place the password on `AgentConfig`, construct a saved profile, or write it to a file. For an idle startup, call parameterless `runtime.connect()` when ready, followed by `logon` and `play` as appropriate. Existing `connect("saved-profile")` and the socket `connect <name>` continue to select saved profiles.

Nested mapping input uses the existing YAML shape:

```python
config = AgentConfig.from_mapping({"auth": {"base_url": "http://dragon:8169", "login_path": "/api/auth/login"}, "connections": {"path": "profiles/connections.json"}, "runtime": {"checkpoint_directory": "state/checkpoints"}}, base_directory=host_data_directory)
```

`host_data_directory` must be absolute. Relative collection-fixture, saved-connection, and checkpoint paths resolve against this explicit base. Relative paths without a base, relative bases, and Windows drive-relative paths are rejected. Absolute paths need no base. Normalization creates no directories or files and does not infer a base from the host's working directory or installed-package location.

Programmatic defaults leave `collection_path`, `connections_path`, and `checkpoint_directory` as `None`. A runtime with no connection source can still start idle. To use a saved catalog, supply `connections_path` explicitly. To enable local recovery, supply an explicit checkpoint directory. Disabling local checkpoints does not disable evidence handoff or scoped KM export. `database="SOMDB"` and `collection_name="Agents"` remain validated configuration fields; the fixture path is never a production agent source.

## YAML compatibility

`AgentConfig.load(path)` applies the standalone path defaults and then calls `from_mapping`:

| Setting | YAML default | Python/mapping default |
| --- | --- | --- |
| Collection fixture | `resources/collections/SOMDB.Agents.json` | `None` |
| Saved connections | `resources/connections.json` | `None` |
| Local checkpoints | `state/checkpoints` | `None` |
| Operator listener | Enabled in the CLI | Always absent from `AgentRuntime` |
| Output | CLI renders events to its console | Host drains events |
| Logging handlers | Configured by CLI startup | Supplied by the host |

YAML paths retain the established base: the parent of a `resources` directory, or the configuration file's directory otherwise. Explicit `null` for `connections.path`, `collection.path`, or `runtime.checkpoint_directory` disables that file source/storage. An empty path is an error. `control.enabled: false` suppresses the CLI's listener; the default is `true`. The library never opens that listener, regardless of this CLI setting.

Ports, booleans, endpoints, localhost control binding, collection names, replacement policy, and level goals receive shared validation. Service URLs reject embedded credentials and query/fragment data so configuration representations do not expose credentials. The KM URL still defaults to the NLP/Ollama URL. Endpoint paths are normalized to begin with `/`.

## Existing authentication

```python
from som_agentic_player import AuthenticatedContext, AgentRuntime

context = AuthenticatedContext.from_json(login_body, auth_base_url=config.auth_base_url, jwt_token=authorization_response_header)
runtime = AgentRuntime("Agent Janky", config, authenticated_context=context)
ready = runtime.start()
```

`login_body` is the existing successful login response with account ID/name and character list. Alternatively, construct the context from an `AuthResponse`. The runtime checks the context against the configured auth service and the enabled agent's account, and adopts a detached authentication snapshot into its own REST client. It does not repeat password login. The token is hidden from the context's representation and remains off the telnet logon line, event stream, configuration, and runtime memory/checkpoints. Character selection and subsequent session binding keep their existing identity checks.

An injected password provider or authenticated context takes precedence over `connections_path`; that file is not read. Supplying both injection options is an error. Neither option overrides persona, enabled state, account name, or character name from the Agents service. Initial bootstrap still selects the service-defined character. An authenticated context supplies REST authentication only: the runtime still owns its game connection. To reuse an existing game connection as well, pass a [HostSession](HostSession.md), which contains its authentication and owns the receive/command-ownership adapter. Do not combine it with the other authentication injection options.

Tests: `python -m unittest tests.TestAgentConfig tests.TestRuntimeConfiguration tests.TestAuthenticatedContext tests.TestRuntimeCli tests.TestRuntimeSessionCleanup`.

For saved-catalog authentication, `connect` uses that profile's `server_url` as the authentication base, with `auth_base_url` as the fallback for an empty profile URL. The configured `login_path` remains in effect. Injected credentials and authenticated contexts continue to use the configured service; selecting another saved profile does not change that configured fallback. A successful saved-profile login updates the effective deployment URL used by session binding.
