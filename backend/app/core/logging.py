"""Central logging setup for the CareFlow API.

Every log line carries the id of the request it belongs to, so one request can be
followed across the access line, application messages and any error:

    2026-12-03 13:05:42 INFO    [a1b2c3d4e5f6] app.api.auth: Login succeeded (user=…)
    2026-12-03 13:05:42 INFO    [a1b2c3d4e5f6] careflow.request: POST /auth/login 200 182ms db=3q/41ms

Settings (environment / .env):
    LOG_LEVEL   DEBUG | INFO | WARNING | ERROR      (default INFO)
    LOG_FORMAT  text | json                          (default text; json for log collectors)
    LOG_FILE    optional path; also writes there, rotating at 10 MB, 5 files kept

Privacy: this is a health app. Never log request bodies, query strings (they carry
search terms such as patient names), tokens, passwords or clinical content. Log
ids (user, clinic, record), counts, status codes and timings instead.
"""

from __future__ import annotations

import json
import logging
import logging.config
from contextvars import ContextVar
from datetime import datetime, timezone

from app.core.config import settings

_request_id: ContextVar[str] = ContextVar("careflow_request_id", default="-")


def get_request_id() -> str:
    return _request_id.get()


def set_request_id(value: str):
    """Returns a token for reset_request_id()."""
    return _request_id.set(value)


def reset_request_id(token) -> None:
    _request_id.reset(token)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id.get()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line, for log collectors (Loki, CloudWatch, Datadog, ...)."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


_configured = False


def configure_logging() -> None:
    """Configure logging once per process (safe to call again)."""
    global _configured
    if _configured:
        return
    level = (settings.log_level or "INFO").upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        level = "INFO"
    formatter = "json" if (settings.log_format or "text").lower() == "json" else "text"

    handlers: dict = {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": formatter,
            "filters": ["request_id"],
            "stream": "ext://sys.stderr",
        },
    }
    if settings.log_file:
        handlers["file"] = {
            "class": "logging.handlers.RotatingFileHandler",
            "formatter": formatter,
            "filters": ["request_id"],
            "filename": settings.log_file,
            "maxBytes": 10 * 1024 * 1024,
            "backupCount": 5,
            "encoding": "utf-8",
        }
    handler_names = list(handlers)

    logging.config.dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {"request_id": {"()": RequestIdFilter}},
        "formatters": {
            "text": {
                "format": "%(asctime)s %(levelname)-7s [%(request_id)s] %(name)s: %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S",
            },
            "json": {"()": JsonFormatter},
        },
        "handlers": handlers,
        "root": {"level": level, "handlers": handler_names},
        "loggers": {
            # Uvicorn's own messages (startup, errors) use the same format and handlers.
            "uvicorn": {"level": level, "handlers": handler_names, "propagate": False},
            "uvicorn.error": {"level": level, "handlers": handler_names, "propagate": False},
            # CareFlow writes its own access line (careflow.request) with timing and the
            # request id, so uvicorn's access log would only duplicate it.
            "uvicorn.access": {"level": "WARNING", "handlers": handler_names, "propagate": False},
            # Noisy libraries: their INFO lines include full URLs and SQL.
            "httpx": {"level": "WARNING"},
            "httpcore": {"level": "WARNING"},
            "hpack": {"level": "WARNING"},
            "sqlalchemy.engine": {"level": "WARNING"},
            "supabase": {"level": "WARNING"},
        },
    })
    _configured = True
    logging.getLogger("careflow").info(
        "Logging configured (level=%s, format=%s, file=%s, environment=%s)",
        level, formatter, "on" if settings.log_file else "off", settings.environment,
    )
