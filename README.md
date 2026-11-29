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

The public exports also include `AgentRuntime`, `RuntimeStatus`, `RuntimeEvent`, and `RuntimeResult`. Other modules live beneath `som_agentic_player`, for example `som_agentic_player.net.rest.AuthClient`. Importing the package or constructing a runtime does not start an agent, configure logging, create files, or modify `sys.path`.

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

`connect`, `logon`, `play`, `idle`, `bootstrap`, and `memory_review` return futures. The runtime serializes these operations with gameplay; the host should poll their completion rather than wait on the UI thread. The library opens no operator control listener and prints no gameplay output. The CLI supplies the listener and renders runtime events. See [Agent Runtime](docs/reference/AgentRuntime.md) for readiness, results, shutdown, and queue limits.

Configuration, saved connections, credentials, collection fixtures, logs, and checkpoints are external to the installed package. Supply your own configuration with `--config` when running outside the checkout. The CLI first looks for `resources/agent.yml` in the working directory, then in the source checkout when available. Relative configuration paths retain their existing resolution rules.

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

The process starts idle, writes `log/agent.log` beside the repository, and listens on `127.0.0.1:9711`. `bootstrap.initial` in `resources/agent.yml` connects the saved account for that agent, logs on its character, and runs bootstrap before waiting for control commands. From another shell, send one command at a time:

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
