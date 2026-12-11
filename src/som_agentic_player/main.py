import argparse
import logging
import os
import sys

from som_agentic_player.agent.AgentConfig import AgentConfig
from som_agentic_player.agent.AgentRegistry import AgentRegistry
from som_agentic_player.net.ClientLog import attach as attach_client_log
from som_agentic_player.net.local.ControlServer import ControlServer
from som_agentic_player.net.local.RuntimeControl import RuntimeControl
from som_agentic_player.net.rest.AgentClient import AgentStoreError
from som_agentic_player.runtime.AgentRuntime import AgentRuntime
from som_agentic_player.runtime.RuntimeSession import load_registry

logger = logging.getLogger(__name__)


def default_config_path() -> str:
    cwd_candidate = os.path.join(os.getcwd(), "resources", "agent.yml")
    if os.path.exists(cwd_candidate):
        return cwd_candidate
    checkout_candidate = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "resources", "agent.yml")
    return checkout_candidate if os.path.exists(checkout_candidate) else cwd_candidate


def list_agents(registry: AgentRegistry) -> None:
    for agent in registry.all():
        state = "enabled" if agent.enabled else "disabled"
        print(f"{agent.name}\t{state}\t{agent.account_name}/{agent.character_name}")


def _render_events(runtime: AgentRuntime) -> None:
    for event in runtime.poll_events(max_events=1024):
        if event.kind in ("info", "gameplay", "error"):
            print(event.message, file=sys.stderr if event.kind == "error" else sys.stdout, flush=True)


def run_agent(agent_name: str, config: AgentConfig) -> int:
    runtime = AgentRuntime(agent_name, config)
    server = None
    runtime.start()
    try:
        while True:
            _render_events(runtime)
            if server is None and getattr(config, "control_enabled", True) and runtime.status().state == "running":
                server = ControlServer(RuntimeControl(runtime), host=config.control_host, port=config.control_port)
                server.start()
            result = runtime.join(0.1)
            if result is not None:
                return result.exit_code
    except KeyboardInterrupt:
        pass
    finally:
        runtime.request_stop()
        while runtime.join(0.1) is None:
            _render_events(runtime)
        _render_events(runtime)
        if server is not None:
            server.stop()
    return runtime.join().exit_code


def configure_logging(log_directory: str) -> str:
    """Write INFO logs to `agent.log` and DEBUG client traffic to `client.log`. Returns the INFO path."""
    os.makedirs(log_directory, exist_ok=True)
    log_file = os.path.join(log_directory, "agent.log")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler()], force=True)
    attach_client_log(log_directory)
    logger.info("Log file %s.", log_file)
    return log_file


def _log_directory() -> str:
    """The `log` folder in the process working directory."""
    return os.path.join(os.getcwd(), "log")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Connect a Springs of MUD agentic player.")
    parser.add_argument("--config", default=default_config_path(), help="Path to agent.yml")
    parser.add_argument("--agent", help="Agent name from SOMDB.Agents")
    parser.add_argument("--list", action="store_true", help="List agents and exit")
    args = parser.parse_args(argv)
    configure_logging(_log_directory())

    config = AgentConfig.load(args.config)
    print(f"Agent config: {config}", flush=True)
    if args.list or not args.agent:
        list_agents(load_registry(config))
        return 0
    return run_agent(args.agent, config)


def cli_main() -> int:
    """CLI error boundary shared by installed and compatibility launchers."""
    try:
        return main()
    except (KeyError, LookupError, ValueError, FileNotFoundError, AgentStoreError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(cli_main())
