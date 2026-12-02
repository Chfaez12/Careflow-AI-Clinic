"""Log how long each API request takes and how much of that is database time.

One line per request goes to the uvicorn log, for example:
    timing GET /auth/clinics/.../doctor/dashboard 200 total=1840ms db=9q/1650ms

The same numbers are sent in a Server-Timing header, so they also show in the
browser's DevTools under Network > Timing.
"""

import logging
import time
from contextvars import ContextVar

from sqlalchemy import event
from sqlalchemy.engine import Engine

logger = logging.getLogger("uvicorn.error")

# A mutable dict per request. Worker threads get a copy of the context that points
# at the same dict, so queries run in the thread pool are counted too.
_request_db: ContextVar[dict | None] = ContextVar("careflow_request_db", default=None)


@event.listens_for(Engine, "before_cursor_execute")
def _before_query(conn, cursor, statement, parameters, context, executemany):
    conn.info.setdefault("careflow_query_start", []).append(time.perf_counter())


@event.listens_for(Engine, "after_cursor_execute")
def _after_query(conn, cursor, statement, parameters, context, executemany):
    starts = conn.info.get("careflow_query_start")
    if not starts:
        return
    elapsed = time.perf_counter() - starts.pop()
    stats = _request_db.get()
    if stats is not None:
        stats["count"] += 1
        stats["seconds"] += elapsed


class RequestTimingMiddleware:
    """Plain ASGI middleware, so it adds almost no overhead and ignores websockets."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return

        stats = {"count": 0, "seconds": 0.0}
        token = _request_db.set(stats)
        started = time.perf_counter()
        status_code = 0

        async def send_with_timing(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                total_ms = (time.perf_counter() - started) * 1000
                header = (
                    f"app;dur={total_ms:.0f}, db;dur={stats['seconds'] * 1000:.0f};desc=\"{stats['count']} queries\""
                )
                message.setdefault("headers", []).append((b"server-timing", header.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_with_timing)
        finally:
            _request_db.reset(token)
            total_ms = (time.perf_counter() - started) * 1000
            logger.info(
                "timing %s %s %s total=%.0fms db=%dq/%.0fms",
                scope.get("method"),
                scope.get("path"),
                status_code,
                total_ms,
                stats["count"],
                stats["seconds"] * 1000,
            )
