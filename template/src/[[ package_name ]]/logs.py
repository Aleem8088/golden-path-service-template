"""Structured JSON logging.

One JSON object per line on stdout, so the node's log agent can ship it
without parsing rules. Context providers (request id, trace id) add
correlation fields to every record emitted while a request is in flight.
"""

import json
import logging
import sys
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

ContextProvider = Callable[[], dict[str, str]]

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_context_providers: list[ContextProvider] = []

# Attributes every LogRecord has. Anything else was passed via `extra=`.
# uvicorn adds `color_message` (ANSI-coloured duplicate of the message); drop it.
_RESERVED = frozenset(
    vars(logging.LogRecord("x", logging.INFO, "x", 0, "x", None, None)).keys()
) | {"message", "asctime", "taskName", "color_message"}


def _request_id_context() -> dict[str, str]:
    request_id = request_id_var.get()
    return {"request_id": request_id} if request_id else {}


def register_context_provider(provider: ContextProvider) -> None:
    """Add a callable whose fields are merged into every log record."""
    if provider not in _context_providers:
        _context_providers.append(provider)


register_context_provider(_request_id_context)


class JsonFormatter(logging.Formatter):
    def __init__(self, service_name: str, version: str) -> None:
        super().__init__()
        self._static = {"service": service_name, "version": version}

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **self._static,
        }
        for provider in _context_providers:
            payload.update(provider())
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str, service_name: str, version: str) -> None:
    """Route the root logger and uvicorn's loggers through the JSON formatter."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service_name, version))

    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)

    for name in ("uvicorn", "uvicorn.error"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True
    # Access logs come from our middleware, which knows the route and request id.
    logging.getLogger("uvicorn.access").disabled = True
