import json
import re

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Sequence

from som_agentic_player.prompt.PromptSubmission import PromptSubmission
from som_agentic_player.util.SharedUtil import SharedUtil


@dataclass
class Prompt:
    """One SOMDB.Prompts document.

    system and user may contain {intent}, {response}, and {score}. tokenize()
    replaces those before the text is submitted to the model.
    """

    name: str
    model: str
    system: str
    user: str
    json_schema: Dict[str, Any]
    tokens: Dict[str, Dict[str, Any]]

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "Prompt":
        if not isinstance(data, dict):
            raise TypeError("Prompt document must be an object")

        normalized = SharedUtil.camel_to_snake_case(data)
        name = str(normalized.get("name", "")).strip()
        model = str(normalized.get("model", "")).strip()
        system = normalized.get("system", "")
        user = normalized.get("user", "")
        json_schema = normalized.get("json_schema", {})
        tokens = data.get("tokens", {})
        if not name or not model:
            raise ValueError("Prompt document requires name and model")
        if not isinstance(system, str) or not isinstance(user, str):
            raise ValueError(f"Prompt '{name}' system and user must be strings")
        if not isinstance(json_schema, dict):
            raise ValueError(f"Prompt '{name}' jsonSchema must be an object")
        if not isinstance(tokens, dict):
            raise ValueError(f"Prompt '{name}' tokens must be an object")
        for token_name, spec in tokens.items():
            if not isinstance(spec, dict) or "example" not in spec:
                raise ValueError(f"Prompt '{name}' token '{token_name}' requires an example")
            text = spec.get("text", "")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"Prompt '{name}' token '{token_name}' requires text")
        return cls(name=name, model=model, system=system, user=user, json_schema=json_schema, tokens=tokens)

    def tokenize(self, score: str | Sequence[str], *intents: str) -> PromptSubmission:
        """Fill intent, response, and score tokens for one model submission."""
        if not self.tokens:
            raise ValueError(f"Prompt '{self.name}' has no tokens.")
        if not intents:
            raise ValueError(f"Prompt '{self.name}' requires one or more intent tokens.")
        if self.system.count("{intent}") != 1 or self.system.count("{response}") != 1:
            raise ValueError(f"Prompt '{self.name}' is missing the {{intent}} or {{response}} placeholder.")
        if self.user.count("{score}") != 1:
            raise ValueError(f"Prompt '{self.name}' is missing the {{score}} placeholder.")

        chosen: list[str] = []
        response: Dict[str, Any] = {}
        phrases: list[str] = []
        for intent in intents:
            name = str(intent).strip()
            if name in chosen:
                raise ValueError(f"Intent token '{name}' was repeated.")
            spec = self.tokens.get(name)
            if spec is None:
                raise ValueError(f"Prompt '{self.name}' has no token '{name}'.")
            chosen.append(name)
            phrases.append(str(spec["text"]).strip())
            for key, value in _example_fields(name, spec["example"]).items():
                if key not in self.json_schema.get("properties", {}):
                    raise ValueError(f"Prompt '{self.name}' token '{name}' uses '{key}', which is not in jsonSchema.")
                response[key] = value

        properties = self.json_schema.get("properties", {})
        schema = {"type": "object", "properties": {key: deepcopy(properties[key]) for key in response}, "required": list(response)}
        response_json = json.dumps(response, indent=2, ensure_ascii=False)
        system = self.system.replace("{response}", response_json, 1).replace("{intent}", ", ".join(phrases), 1)
        user = self.user.replace("{score}", _score_text(score), 1)
        return PromptSubmission(name=self.name, model=self.model, system=system, user=user, json_schema=schema, intents=tuple(chosen))

    def for_text(self, text: str) -> PromptSubmission:
        """Put live server text in the user field. A sample user is not sent."""
        body = text if isinstance(text, str) else ""
        if not body.strip():
            raise ValueError("User prompt cannot be null or empty")
        placeholders = _USER_PLACEHOLDER.findall(self.user)
        user = self.user.replace(placeholders[0], body, 1) if len(placeholders) == 1 else body
        return PromptSubmission(name=self.name, model=self.model, system=self.system, user=user, json_schema=dict(self.json_schema), intents=())


_USER_PLACEHOLDER = re.compile(r"\{[A-Za-z][A-Za-z0-9]*\}")


def _example_fields(name: str, example: Any) -> Mapping[str, Any]:
    if isinstance(example, dict):
        return example
    return {name: example}


def _score_text(score: str | Sequence[str]) -> str:
    if isinstance(score, str):
        return score
    if isinstance(score, Sequence):
        return "\n".join(str(line) for line in score)
    raise TypeError("Score text must be a string or a sequence of lines.")
