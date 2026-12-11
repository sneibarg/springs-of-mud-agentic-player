import json
import logging
import os
import re


logger = logging.getLogger("som_agentic_player.client")

_SECRET_KEY = re.compile(r"password|authorization|jwt|token|secret", re.IGNORECASE)
_BEARER = re.compile(r"Bearer\s+\S+", re.IGNORECASE)


def attach(directory: str) -> str:
    """Write DEBUG client text and REST exchanges to `client.log`. Returns that path."""
    path = os.path.join(directory, "client.log")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.debug("Client log %s.", path)
    return path


def text(direction: str, line: str) -> None:
    """Record one game line the client sent or received."""
    _debug("%s %r", direction, line)


def rest_call(method: str, url: str, payload, call):
    """Perform one REST call and record its payload and response body."""
    _debug("REST %s %s %s", method, url, _dump(redact(payload)))
    try:
        response = call()
    except Exception as exc:
        _debug("REST %s %s failed %s", method, url, exc.__class__.__name__)
        raise
    _debug("REST %s %s -> %s %s", method, url, getattr(response, "status_code", ""), _dump(redact(_response_body(response))))
    return response


def redact(value):
    """Hide passwords, tokens, and bearer values before they reach the log."""
    if isinstance(value, dict):
        return {key: "***" if _secret_key(key) else redact(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _BEARER.sub("Bearer ***", value)
    return value


def _secret_key(key) -> bool:
    return _SECRET_KEY.search(str(key).replace("-", "").replace("_", "")) is not None


def _response_body(response):
    parser = getattr(response, "json", None)
    if callable(parser):
        try:
            return parser()
        except Exception:
            pass
    body = getattr(response, "text", None)
    return body if isinstance(body, str) else ""


def _dump(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        return ""


def _debug(message, *args) -> None:
    try:
        logger.debug(message, *args)
    except Exception:
        return
