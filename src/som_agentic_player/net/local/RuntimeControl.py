from som_agentic_player.runtime.AgentRuntime import AgentRuntime
from som_agentic_player.control.RuntimeOperationError import RuntimeOperationError


class RuntimeControl:
    """Translate the existing control socket's synchronous replies to worker requests."""

    def __init__(self, runtime: AgentRuntime):
        self.runtime = runtime

    def handle(self, command: str) -> str:
        try:
            verb = command.split(maxsplit=1)[0]
            status = self.runtime.status()
            if status.state not in ("starting", "running"):
                return "Agent runtime is unavailable."
            if verb in ("play", "bootstrap") and not status.logged_on:
                return f"Log on with an available character before {verb}."
            future = self.runtime.submit(command)
            if verb in ("idle", "play", "bootstrap") and not future.done():
                return verb.capitalize() + "."
            return future.result().message
        except RuntimeOperationError as exc:
            return str(exc)
        except Exception:
            return "Agent runtime is unavailable."
