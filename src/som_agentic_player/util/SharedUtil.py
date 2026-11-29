import re

from typing import Any, Dict


class SharedUtil:
    @staticmethod
    def camel_to_snake_case(dictionary: Dict[str, Any]) -> Dict[str, Any]:
        if dictionary is None:
            return {}

        def camel_case_to_snake_case(key: str) -> str:
            spaced = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", key)
            return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", spaced).lower()

        return {camel_case_to_snake_case(str(key)): value for key, value in dictionary.items()}

    @staticmethod
    def snake_to_camel(key: str) -> str:
        parts = str(key).split("_")
        if len(parts) == 1:
            return str(key)
        return parts[0] + "".join(part[:1].upper() + part[1:] for part in parts[1:])

    @staticmethod
    def camel_keys(value):
        if isinstance(value, list):
            return [SharedUtil.camel_keys(item) for item in value]
        if isinstance(value, dict):
            return {SharedUtil.snake_to_camel(key): SharedUtil.camel_keys(item) for key, item in value.items()}
        return value

    @staticmethod
    def snake_tree(value: Any) -> Any:
        if isinstance(value, dict):
            converted = SharedUtil.camel_to_snake_case(value)
            return {key: SharedUtil.snake_tree(item) for key, item in converted.items()}
        if isinstance(value, list):
            return [SharedUtil.snake_tree(item) for item in value]
        return value
