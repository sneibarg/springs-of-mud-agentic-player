from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from som_agentic_player.agent.AgentCollection import AgentCollection
from som_agentic_player.play.LevelGoal import LevelGoal


@dataclass(frozen=True)
class AgentConfig:
    auth_base_url: str
    login_path: str
    telnet_host: str
    telnet_port: int
    telnet_replace_existing: str
    api_base_url: str
    agents_path: str
    prompts_path: str
    ollama_base_url: str
    ollama_path: str
    database: str
    collection_name: str
    collection_path: Path
    connections_path: Path
    control_host: str
    control_port: int
    initial_bootstrap: bool
    defer_bootstrap: bool
    km_base_url: str
    km_query_path: str
    km_assertions_path: str
    km_baseline_path: str
    level_goal: LevelGoal | None
    km_players_path: str = "/km/players"
    checkpoint_directory: Path | None = None

    @classmethod
    def load(cls, path: str) -> "AgentConfig":
        import yaml

        config_path = Path(path).resolve()
        with config_path.open(encoding="utf-8") as handle:
            raw = yaml.safe_load(handle) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"{config_path} must be a YAML mapping")

        auth = _section(raw, "auth")
        telnet = _section(raw, "telnet")
        api = _section(raw, "api")
        ollama = _section(raw, "ollama")
        collection = _section(raw, "collection")
        connections = _section(raw, "connections")
        control = _section(raw, "control")
        auth_base_url = str(auth.get("base_url", "")).strip().rstrip("/")
        login_path = str(auth.get("login_path", "")).strip()
        if not auth_base_url:
            raise ValueError("auth.base_url is required")
        if not login_path.startswith("/"):
            raise ValueError("auth.login_path is required")
        api_base_url = str(api.get("base_url", "http://dragon:9080")).rstrip("/")
        replace_existing = str(telnet.get("replace_existing", "Y")).strip().upper()[:1] or "Y"
        if replace_existing not in ("Y", "N"):
            raise ValueError("telnet.replace_existing must be Y or N")
        database = str(collection.get("database", AgentCollection.DATABASE))
        collection_name = str(collection.get("name", AgentCollection.NAME))
        if database != AgentCollection.DATABASE or collection_name != AgentCollection.NAME:
            raise ValueError(f"Expected {AgentCollection.DATABASE}.{AgentCollection.NAME}, " f"got {database}.{collection_name}")

        collection_path = Path(str(collection.get("path", f"resources/collections/{AgentCollection.FILENAME}")))
        if not collection_path.is_absolute():
            collection_path = _repo_root(config_path) / collection_path
        connections_path = Path(str(connections.get("path", "resources/connections.json")))
        if not connections_path.is_absolute():
            connections_path = _repo_root(config_path) / connections_path
        control_host = _loopback_host(control.get("host", "127.0.0.1"))
        try:
            control_port = int(control.get("port", 9711))
        except (TypeError, ValueError):
            raise ValueError("control.port must be a TCP port") from None
        if not 1 <= control_port <= 65535:
            raise ValueError("control.port must be a TCP port")
        bootstrap = _section(raw, "bootstrap")
        initial_bootstrap = bootstrap.get("initial", False)
        if not isinstance(initial_bootstrap, bool):
            raise ValueError("bootstrap.initial must be a boolean")
        defer_bootstrap = bootstrap.get("defer", False)
        if not isinstance(defer_bootstrap, bool):
            raise ValueError("bootstrap.defer must be a boolean")
        ollama_base_url = str(ollama.get("base_url", "http://localhost:9081")).rstrip("/")
        ollama_path = str(ollama.get("path", "/ollama/completions"))
        km = raw.get("km", None)
        if km is None:
            km = {}
        if not isinstance(km, dict):
            raise ValueError("Config section 'km' must be a mapping")
        km_base_url = str(km.get("base_url", "")).strip().rstrip("/") or ollama_base_url
        goal_value = raw.get("goal", None)
        level_goal = None
        if goal_value is not None:
            if not isinstance(goal_value, dict):
                raise ValueError("Config section 'goal' must be a mapping")
            level_goal = LevelGoal.from_section(goal_value)
        runtime = _section(raw, "runtime")
        checkpoint_value = runtime.get("checkpoint_directory", "state/checkpoints")
        if not isinstance(checkpoint_value, str) or not checkpoint_value.strip():
            raise ValueError("runtime.checkpoint_directory must be a nonempty path")
        checkpoint_directory = Path(checkpoint_value.strip())
        if not checkpoint_directory.is_absolute():
            checkpoint_directory = _repo_root(config_path) / checkpoint_directory

        return cls(checkpoint_directory=checkpoint_directory, auth_base_url=auth_base_url, login_path=login_path, telnet_host=str(telnet.get("host", "localhost")), telnet_port=int(telnet.get("port", 6969)), telnet_replace_existing=replace_existing, api_base_url=api_base_url, agents_path=_api_path(api.get("agents_path", "/api/v1/agents")), prompts_path=_api_path(api.get("prompts_path", "/api/v1/agent-prompts")), ollama_base_url=ollama_base_url, ollama_path=ollama_path, database=database, collection_name=collection_name, collection_path=collection_path, connections_path=connections_path, control_host=control_host, control_port=control_port, initial_bootstrap=initial_bootstrap, defer_bootstrap=defer_bootstrap, km_base_url=km_base_url, km_query_path=_api_path(km.get("query_path", "/km/query")), km_assertions_path=_api_path(km.get("assertions_path", "/km/assertions")), km_baseline_path=_api_path(km.get("baseline_path", "/km/baseline")), level_goal=level_goal, km_players_path=_api_path(km.get("players_path", "/km/players")))


def _api_path(value: object) -> str:
    path = str(value or "").strip()
    if not path.startswith("/"):
        path = f"/{path}"
    return path


def _section(raw: Dict[str, Any], name: str) -> Dict[str, Any]:
    value = raw.get(name, {})
    if not isinstance(value, dict):
        raise ValueError(f"Config section '{name}' must be a mapping")
    return value


def _loopback_host(value: object) -> str:
    cleaned = str(value or "").strip().lower()
    if cleaned in {"localhost", "127.0.0.1"}:
        return "127.0.0.1"
    raise ValueError("Control host must be localhost")


def _repo_root(config_path: Path) -> Path:
    if config_path.parent.name == "resources":
        return config_path.parent.parent
    return config_path.parent
