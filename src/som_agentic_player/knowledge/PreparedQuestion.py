from som_agentic_player.memory.InferenceRequest import InferenceRequest


class PreparedQuestion:
    def __init__(self, request: InferenceRequest, expressions, *, query_start: int = 0):
        self.request = request
        self._expressions = tuple(expressions)
        self.query_start = query_start

    def expressions(self) -> list[str]:
        return list(self._expressions)
