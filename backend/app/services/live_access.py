"""Shared access checks for the live (WebSocket) feeds.

A WebSocket is authenticated once, when it connects, but can stay open for
hours. These helpers make sure a feed:

* only accepts connections from the CareFlow frontend's own origin, so another
  website cannot open it with the user's cookies,
* respects two-step verification, and
* closes when the session token expires or access is removed while it is open.
  Clients reconnect after refreshing their session (code 4401) and stop when
  access is gone (code 4403).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from fastapi import WebSocket

from app.core.config import settings

logger = logging.getLogger(__name__)

RECHECK_SECONDS = 30
CLOSE_SESSION_EXPIRED = 4401
CLOSE_ACCESS_REMOVED = 4403


def origin_allowed(websocket: WebSocket) -> bool:
    """True if the handshake comes from an allowed frontend origin.

    Browsers always send Origin on WebSocket handshakes, which is what
    cross-site hijacking relies on. Non-browser clients may omit it; they
    cannot ride on a victim's cookies, so a missing Origin is allowed.
    """
    origin = websocket.headers.get("origin")
    if not origin:
        return True
    allowed = {item.strip().rstrip("/") for item in settings.cors_origins.split(",") if item.strip()}
    if settings.frontend_url.strip():
        allowed.add(settings.frontend_url.strip().rstrip("/"))
    return origin.rstrip("/") in allowed


def mfa_satisfied(profile, claims: dict) -> bool:
    """Accounts with an authenticator must have completed it (AAL2)."""
    return not getattr(profile, "mfa_enabled", False) or claims.get("aal") == "aal2"


def seconds_until_expiry(claims: dict) -> float:
    exp = claims.get("exp")
    return float(exp) - time.time() if isinstance(exp, (int, float)) else 0.0


async def watch_session(websocket: WebSocket, claims: dict, still_allowed: Callable[[], bool]) -> None:
    """Close the socket when its token expires or access is revoked.

    ``still_allowed`` is a blocking check (it reads the database), so it runs in
    a worker thread. This coroutine returns after closing the socket.
    """
    while True:
        remaining = seconds_until_expiry(claims)
        if remaining <= 0:
            await _close(websocket, CLOSE_SESSION_EXPIRED, "Session expired. Reconnect to continue.")
            return
        await asyncio.sleep(min(RECHECK_SECONDS, remaining))
        if seconds_until_expiry(claims) <= 0:
            await _close(websocket, CLOSE_SESSION_EXPIRED, "Session expired. Reconnect to continue.")
            return
        try:
            allowed = await asyncio.to_thread(still_allowed)
        except Exception as exc:  # a failed check must not keep the feed open
            logger.warning("Live feed access re-check failed (%s)", type(exc).__name__)
            allowed = False
        if not allowed:
            await _close(websocket, CLOSE_ACCESS_REMOVED, "Access to this live feed has ended.")
            return


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    try:
        await websocket.close(code=code, reason=reason)
    except RuntimeError:
        pass  # already closed
