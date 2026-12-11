# springs-of-mud-agentic-player

Python runtime for Springs of MUD agentic player characters.

Agents are documents in the `SOMDB` collection `Agents`, served by `GET /api/v1/agents` on som-server-modulith. `resources/collections/SOMDB.Agents.json` remains a unit-test fixture.

The runtime logs in through the same `/api/auth/login` endpoint as `springs-of-mud-ui`. Saved accounts are in `resources/connections.json`, with the password obfuscated the same way as the UI. After `connect`, `logon` accepts only a character from that account. `Bootstrapper` then reads the available help pages and records areas, mobiles, non-player characters, and other players.

## Setup

```powershell
pip install -e .
```

The distribution is named `som-agentic-player`; its Python import namespace is `som_agentic_player`. Python 3.10 or newer is required. To install a release wheel, use `pip install path/to/som_agentic_player-0.1.0-py3-none-any.whl`.

```python
from som_agentic_player import Agent, AgentConfig, AgentRegistry

config = AgentConfig.load("/path/to/resources/agent.yml")
```

The public exports also include `AgentRuntime`, `AuthenticatedContext`, `HostSession`, `HostSessionStatus`, `HostSessionError`, `HostSessionBusy`, `RuntimeStatus`, `RuntimeEvent`, `RuntimeResult`, `RuntimeOperationFuture`, `RuntimeOperationResult`, and `RuntimeOperationError`. Other modules live beneath `som_agentic_player`, for example `som_agentic_player.net.rest.AuthClient`. Importing the package or constructing a runtime does not start an agent, configure logging, create files, or modify `sys.path`.

```python
from som_agentic_player import AgentConfig, AgentRuntime

runtime = AgentRuntime("Agent Janky", AgentConfig.load("/path/to/resources/agent.yml"))
ready = runtime.start()  # Returns a Future immediately; startup runs on a worker.

# In the host's update loop, inspect ready.done(), runtime.status(), and events.
events = runtime.poll_events()
status = runtime.status()

# On host shutdown, request a stop and keep polling join until it returns a result.
runtime.request_stop()
outcome = runtime.join(timeout=0)  # None while work or cleanup is still running.
```

`connect`, `logon`, `play`, `idle`, `bootstrap`, and `manual` return request futures with IDs and acceptance flags. Successful operations resolve to immutable `RuntimeOperationResult` values; failures raise `RuntimeOperationError` with a stable code. `memory_review` returns a detached review through its future. The runtime serializes these operations with gameplay; the host should poll their completion rather than wait on the UI thread. The library opens no operator control listener and prints no gameplay output. The CLI supplies the listener and renders runtime events. See [Agent Runtime](docs/reference/AgentRuntime.md) for readiness, results, shutdown, and queue limits.

Configuration, saved connections, credentials, collection fixtures, logs, and checkpoints are external to the installed package. Supply your own configuration with `--config` when running outside the checkout. The CLI first looks for `resources/agent.yml` in the working directory, then in the source checkout when available. Relative configuration paths retain their existing resolution rules.

## Programmatic configuration

Use `AgentConfig(...)` with snake_case fields or `AgentConfig.from_mapping(...)` with the existing nested YAML shape. Both share YAML loading's validation. Programmatic configuration defaults to no saved-connection file and no local checkpoints. Supply absolute paths or an explicit absolute `base_directory` for relative paths.

```python
config = AgentConfig(auth_base_url="http://dragon:8169", login_path="/api/auth/login", initial_bootstrap=True)
runtime = AgentRuntime("Agent Janky", config, credentials_provider=credential_store.password_for)
ready = runtime.start()
```

The password provider receives the account name from the Agents service. You can instead pass `authenticated_context=AuthenticatedContext.from_json(login_body, auth_base_url=config.auth_base_url, jwt_token=authorization_header)` to reuse an existing login. Injected authentication skips the saved-connection file. YAML retains today's defaults; `control.enabled: false` disables the CLI listener. See [Configuration](docs/reference/Configuration.md) for path rules, source precedence, and examples.

## Host-provided game connection

Pass `host_session=HostSession(authentication, character_name, telnet_host=game_host, telnet_port=game_port, send_line=submit_game_command)` to use a connection the host already logged on. Use the host’s normal command-submission function, including its usual input echo. Keep displaying received text through the normal human-player transcript, feed a copy of each decoded line to `session.feed_line(line)`, and route manual commands through `session.send_manual(command)`. The adapter does not render or duplicate gameplay text.

`play()` acquires command ownership; `idle()` retains it. `manual()` returns a future that releases it after the current exchange is fully observed. Borrowed connections remain open on runtime shutdown by default. See [Host Sessions](docs/reference/HostSession.md) for the complete adapter contract, closing policy, disconnect notification, and recovery.

## Run

After installation, list agents from the service or start an enabled agent by name:

```powershell
som-agentic-player --config C:/path/to/resources/agent.yml --list
som-agentic-player --config C:/path/to/resources/agent.yml --agent "Agent Janky"
som-agentic-control connect SpringsOfMUD
som-agentic-control list
som-agentic-control logon Janky
som-agentic-control play
```

`python -m som_agentic_player` and `python -m som_agentic_player.cli` are equivalent runtime and control launchers. Existing source-checkout commands remain supported:

```powershell
$env:PYTHONPATH = "src"
python -m main --list
python -m main --agent example-agent
```

The process starts idle, creates `log` in its working directory, writes `log/agent.log` there, and listens on `127.0.0.1:9711`. Game lines and REST payloads, including their response bodies, are written at DEBUG to `log/client.log`. Passwords, tokens, and Authorization headers are omitted from that file. `bootstrap.initial` in `resources/agent.yml` connects the saved account for that agent, logs on its character, and runs bootstrap before waiting for control commands. From another shell, send one command at a time:

```powershell
$env:PYTHONPATH = "src"
python -m cli connect SpringsOfMUD
python -m cli list
python -m cli logon <character>
python -m cli play
```

`logon` accepts only a character printed by `list`. The CLI and the listener accept only `idle`, `play`, `bootstrap`, `list`, `connect <name>`, `logon <name>`, `memory`, and `output [on|off|file [off|path]]`. `python src/main.py --list` works without `PYTHONPATH`.

Auth is `auth.base_url` and `auth.login_path` in `resources/agent.yml`. A saved connection does not replace that URL. Its telnet host is used when it names one.

## Test

```powershell
python -m unittest discover -s tests
```

Packaging and namespace regression tests: `python -m unittest tests.test_package_imports`. Build release artifacts with `pip install build` followed by `python -m build`.

Jenkins builds and verifies Python distributions, then publishes main builds and release tags to the existing Nexus server. See [Publishing](docs/reference/Publishing.md) for repository setup, Jenkins credentials, versioning, and installing the library in the UI repository.
