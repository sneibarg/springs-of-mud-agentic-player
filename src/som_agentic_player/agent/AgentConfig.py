from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from som_agentic_player.agent.AgentCollection import AgentCollection
from som_agentic_player.knowledge.LevelGoal import LevelGoal


@dataclass(frozen=True)
class AgentConfig:
    auth_base_url: str
    login_path: str
    telnet_host: str = "localhost"
    telnet_port: int = 6969
    telnet_replace_existing: str = "Y"
    api_base_url: str = "http://dragon:9080"
    agents_path: str = "/api/v1/agents"
    prompts_path: str = "/api/v1/agent-prompts"
    ollama_base_url: str = "http://localhost:9081"
    ollama_path: str = "/ollama/completions"
    database: str = AgentCollection.DATABASE
    collection_name: str = AgentCollection.NAME
    collection_path: Path | None = None
    connections_path: Path | None = None
    control_host: str = "127.0.0.1"
    control_port: int = 9711
    initial_bootstrap: bool = False
    defer_bootstrap: bool = False
    km_base_url: str | None = None
    km_query_path: str = "/km/query"
    km_assertions_path: str = "/km/assertions"
    km_baseline_path: str = "/km/baseline"
    level_goal: LevelGoal | None = None
    km_players_path: str = "/km/players"
    checkpoint_directory: Path | None = None
    base_directory: Path | None = None
    control_enabled: bool = True

    def __post_init__(self) -> None:
        for field, name in (("auth_base_url", "auth.base_url"), ("api_base_url", "api.base_url"), ("ollama_base_url", "ollama.base_url")):
            object.__setattr__(self, field, _base_url(getattr(self, field), name))
        if not isinstance(self.login_path, str) or not self.login_path.strip().startswith("/"):
            raise ValueError("auth.login_path is required")
        object.__setattr__(self, "login_path", self.login_path.strip())
        object.__setattr__(self, "telnet_host", _text(self.telnet_host, "telnet.host"))
        object.__setattr__(self, "telnet_port", _port(self.telnet_port, "telnet.port"))
        replacement = _text(self.telnet_replace_existing, "telnet.replace_existing").upper()
        if replacement not in ("Y", "N"):
            raise ValueError("telnet.replace_existing must be Y or N")
        object.__setattr__(self, "telnet_replace_existing", replacement)
        if self.database != AgentCollection.DATABASE or self.collection_name != AgentCollection.NAME:
            raise ValueError(f"Expected {AgentCollection.DATABASE}.{AgentCollection.NAME}, got {self.database}.{self.collection_name}")
        object.__setattr__(self, "control_host", _loopback_host(self.control_host))
        object.__setattr__(self, "control_port", _port(self.control_port, "control.port"))
        for field, name in (("initial_bootstrap", "bootstrap.initial"), ("defer_bootstrap", "bootstrap.defer"), ("control_enabled", "control.enabled")):
            if not isinstance(getattr(self, field), bool):
                raise ValueError(f"{name} must be a boolean")
        for field, name in (("agents_path", "api.agents_path"), ("prompts_path", "api.prompts_path"), ("ollama_path", "ollama.path"), ("km_query_path", "km.query_path"), ("km_assertions_path", "km.assertions_path"), ("km_baseline_path", "km.baseline_path"), ("km_players_path", "km.players_path")):
            object.__setattr__(self, field, _api_path(getattr(self, field), name))
        km_url = self.ollama_base_url if self.km_base_url is None or self.km_base_url == "" else _base_url(self.km_base_url, "km.base_url")
        object.__setattr__(self, "km_base_url", km_url)
        base = _path(self.base_directory, "base_directory", None)
        object.__setattr__(self, "base_directory", base)
        for field, name in (("collection_path", "collection.path"), ("connections_path", "connections.path"), ("checkpoint_directory", "runtime.checkpoint_directory")):
            object.__setattr__(self, field, _path(getattr(self, field), name, base))
        if self.level_goal is not None:
            if not isinstance(self.level_goal, LevelGoal):
                raise ValueError("level_goal must be a LevelGoal or None")
            LevelGoal.from_section({"kind": self.level_goal.kind, "level": self.level_goal.target_level, "risk": self.level_goal.risk, "minutes": self.level_goal.minutes})

    @classmethod
    def load(cls, path: str | Path) -> "AgentConfig":
        import yaml

        config_path = Path(path).resolve()
        with config_path.open(encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
        if raw is None:
            raw = {}
        if not isinstance(raw, Mapping):
            raise ValueError(f"{config_path} must be a YAML mapping")
        raw = dict(raw)
        for section, key, default in (("collection", "path", f"resources/collections/{AgentCollection.FILENAME}"), ("connections", "path", "resources/connections.json"), ("runtime", "checkpoint_directory", "state/checkpoints")):
            values = dict(_section(raw, section))
            values.setdefault(key, default)
            raw[section] = values
        return cls.from_mapping(raw, base_directory=_repo_root(config_path))

    @classmethod
    def from_mapping(cls, raw: Mapping, *, base_directory: str | Path | None = None) -> "AgentConfig":
        if not isinstance(raw, Mapping):
            raise ValueError("Configuration must be a mapping")
        auth = _section(raw, "auth")
        telnet = _section(raw, "telnet")
        api = _section(raw, "api")
        ollama = _section(raw, "ollama")
        collection = _section(raw, "collection")
        connections = _section(raw, "connections")
        control = _section(raw, "control")
        bootstrap = _section(raw, "bootstrap")
        km = _section(raw, "km") if raw.get("km") is not None else {}
        runtime = _section(raw, "runtime")
        goal = raw.get("goal")
        level_goal = None if goal is None else LevelGoal.from_section(dict(goal) if isinstance(goal, Mapping) else goal)
        return cls(auth_base_url=auth.get("base_url", ""), login_path=auth.get("login_path", ""), telnet_host=telnet.get("host", "localhost"), telnet_port=telnet.get("port", 6969), telnet_replace_existing=telnet.get("replace_existing", "Y"), api_base_url=api.get("base_url", "http://dragon:9080"), agents_path=api.get("agents_path", "/api/v1/agents"), prompts_path=api.get("prompts_path", "/api/v1/agent-prompts"), ollama_base_url=ollama.get("base_url", "http://localhost:9081"), ollama_path=ollama.get("path", "/ollama/completions"), database=collection.get("database", AgentCollection.DATABASE), collection_name=collection.get("name", AgentCollection.NAME), collection_path=collection.get("path"), connections_path=connections.get("path"), control_host=control.get("host", "127.0.0.1"), control_port=control.get("port", 9711), control_enabled=control.get("enabled", True), initial_bootstrap=bootstrap.get("initial", False), defer_bootstrap=bootstrap.get("defer", False), km_base_url=km.get("base_url"), km_query_path=km.get("query_path", "/km/query"), km_assertions_path=km.get("assertions_path", "/km/assertions"), km_baseline_path=km.get("baseline_path", "/km/baseline"), km_players_path=km.get("players_path", "/km/players"), checkpoint_directory=runtime.get("checkpoint_directory"), level_goal=level_goal, base_directory=base_directory)


def _text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return value.strip()


def _base_url(value, name: str) -> str:
    text = _text(value, name).rstrip("/")
    try:
        parsed = urlsplit(text)
        valid = parsed.scheme in ("http", "https") and parsed.hostname and parsed.port != 0 and parsed.username is None and parsed.password is None and not parsed.query and not parsed.fragment and not any(character.isspace() for character in text)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(f"{name} must be an HTTP(S) URL without credentials, query, or fragment")
    return text


def _port(value, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"{name} must be a TCP port")
    try:
        port = int(value)
    except ValueError:
        raise ValueError(f"{name} must be a TCP port") from None
    if not 1 <= port <= 65535:
        raise ValueError(f"{name} must be a TCP port")
    return port


def _api_path(value, name: str) -> str:
    path = _text(value, name)
    return path if path.startswith("/") else f"/{path}"


def _path(value, name: str, base: Path | None) -> Path | None:
    if value is None:
        return None
    if not isinstance(value, (str, Path)) or not str(value).strip():
        raise ValueError(f"{name} must be a nonempty path or None")
    path = Path(str(value).strip())
    if path.drive and not path.is_absolute():
        raise ValueError(f"{name} must not be drive-relative")
    if not path.is_absolute():
        if base is None:
            raise ValueError(f"{name} requires an absolute path or an explicit base_directory")
        path = base / path
    return path.resolve()


def _section(raw: Mapping, name: str) -> Mapping:
    value = raw.get(name, {})
    if not isinstance(value, Mapping):
        raise ValueError(f"Config section '{name}' must be a mapping")
    return value


def _loopback_host(value) -> str:
    if isinstance(value, str) and value.strip().lower() in {"localhost", "127.0.0.1"}:
        return "127.0.0.1"
    raise ValueError("Control host must be localhost")


def _repo_root(config_path: Path) -> Path:
    return config_path.parent.parent if config_path.parent.name == "resources" else config_path.parent
