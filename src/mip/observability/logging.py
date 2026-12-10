"""Structured JSON logging with secret redaction and correlation IDs."""

from __future__ import annotations

import logging
import re
import sys
from contextvars import ContextVar
from typing import Any

import structlog

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

_SENSITIVE_KEY_RE = re.compile(
    r"(key|secret|token|password|passwd|dsn|authorization|cookie)",
    re.IGNORECASE,
)
_DSN_CREDENTIALS_RE = re.compile(r"(://[^:/@\s]+:)([^/@\s]+)(@)")
_REDACTED = "***REDACTED***"


def _scrub_string(value: str) -> str:
    return _DSN_CREDENTIALS_RE.sub(rf"\1{_REDACTED}\3", value)


def _redact_value(key: str, value: Any) -> Any:
    if _SENSITIVE_KEY_RE.search(key):
        return _REDACTED
    if isinstance(value, dict):
        return {str(k): _redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(key, item) for item in value]
    if isinstance(value, str):
        return _scrub_string(value)
    return value


def redact_sensitive_processor(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Structlog processor that redacts sensitive keys and embedded DSN credentials."""
    return {str(k): _redact_value(str(k), v) for k, v in event_dict.items()}


def add_request_id_processor(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Inject correlation request_id from contextvars when present."""
    req_id = request_id_ctx.get()
    if req_id is not None and "request_id" not in event_dict:
        event_dict["request_id"] = req_id
    return event_dict


def configure_logging(log_level: str = "INFO", log_format: str = "json") -> None:
    """Configure structlog and stdlib root logging."""
    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        add_request_id_processor,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact_sensitive_processor,
    ]

    renderer: Any = (
        structlog.processors.JSONRenderer()
        if log_format == "json"
        else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, log_level.upper(), logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, log_level.upper(), logging.INFO),
        force=True,
    )


def get_logger(name: str) -> Any:
    """Return a bound structlog logger."""
    return structlog.get_logger(name)
