from dataclasses import dataclass

from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass(frozen=True)
class InferenceResult:
    request: InferenceRequest
    answers: tuple[KmAnswer, ...]

    def __len__(self):
        return len(self.answers)

    def __iter__(self):
        return iter(self.answers)

    def __getitem__(self, index):
        return self.answers[index]

    @classmethod
    def from_json(cls, data: dict) -> "InferenceResult":
        payload = SharedUtil.snake_tree(data)
        return cls(request=InferenceRequest.from_json(payload["request"]), answers=tuple(KmAnswer.from_json(answer) for answer in payload["answers"]))
