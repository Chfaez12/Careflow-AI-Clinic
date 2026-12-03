"""Request logging: one access line per request, with a request id and timings.

    INFO    [a1b2c3d4e5f6] careflow.request: GET /auth/clinics/.../doctor/dashboard 200 1840ms db=9q/1650ms

* Every request gets an id. A safe X-Request-ID sent by a proxy or the frontend is
  reused, otherwise one is generated. It is returned in the X-Request-ID response
  header and added to every log line written while the request runs.
* Total and database time are also sent in a Server-Timing header (browser
  DevTools > Network > Timing).
* Unhandled errors are logged here once, with the traceback and request id.
* Only the method and path are logged, never the query string or body: query
  strings can carry patient search terms.
"""

import logging
import re
import time
import uuid
from contextvars import ContextVar

from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.core.logging import reset_request_id, set_request_id

logger = logging.getLogger("careflow.request")
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
SLOW_REQUEST_MS = 3000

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

        incoming = dict(scope.get("headers") or []).get(b"x-request-id", b"").decode("latin-1")
        request_id = incoming if _SAFE_REQUEST_ID.match(incoming) else uuid.uuid4().hex[:12]
        id_token = set_request_id(request_id)
        stats = {"count": 0, "seconds": 0.0}
        token = _request_db.set(stats)
        started = time.perf_counter()
        status_code = 0
        response_started = False

        async def send_with_timing(message):
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                total_ms = (time.perf_counter() - started) * 1000
                header = (
                    f"app;dur={total_ms:.0f}, db;dur={stats['seconds'] * 1000:.0f};desc=\"{stats['count']} queries\""
                )
                headers = message.setdefault("headers", [])
                headers.append((b"server-timing", header.encode()))
                headers.append((b"x-request-id", request_id.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_with_timing)
        except Exception:
            # FastAPI has already sent the 500 response by the time the error gets here
            # (see the handler in main.py). Log it once, with the request id, and do not
            # re-raise: uvicorn would print the same traceback again without the id.
            status_code = status_code or 500
            logger.exception("Unhandled error in %s %s", scope.get("method"), scope.get("path"))
            if not response_started:
                raise
        finally:
            _request_db.reset(token)
            total_ms = (time.perf_counter() - started) * 1000
            level = logging.INFO
            if status_code >= 500:
                level = logging.ERROR
            elif total_ms >= SLOW_REQUEST_MS:
                level = logging.WARNING
            logger.log(
                level,
                "%s %s %s %.0fms db=%dq/%.0fms%s",
                scope.get("method"),
                scope.get("path"),
                status_code,
                total_ms,
                stats["count"],
                stats["seconds"] * 1000,
                " SLOW" if total_ms >= SLOW_REQUEST_MS else "",
            )
            reset_request_id(id_token)
