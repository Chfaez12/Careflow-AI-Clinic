from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from dataclasses import dataclass

from fastapi import HTTPException, Request, status

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Limit:
    attempts: int
    window_seconds: int


# Tuned for people, not scripts: a few mistakes are fine, guessing is not.
LOGIN_PER_IP = Limit(60, 15 * 60)  # a whole clinic often shares one IP
LOGIN_PER_ACCOUNT = Limit(8, 15 * 60)
SIGNUP_PER_IP = Limit(5, 60 * 60)
RESET_PER_IP = Limit(10, 60 * 60)
RESET_PER_ACCOUNT = Limit(3, 60 * 60)
MFA_PER_ACCOUNT = Limit(6, 10 * 60)  # 6-digit codes: keep guessing impractical
MFA_PER_IP = Limit(60, 10 * 60)
SESSION_EXCHANGE_PER_IP = Limit(20, 10 * 60)
REFRESH_PER_IP = Limit(300, 10 * 60)
BOOTSTRAP_PER_IP = Limit(5, 60 * 60)

_MAX_KEYS = 50_000  # bound memory if someone sprays many keys


class _Limiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: Limit) -> int:
        """Record one attempt. Returns 0 if allowed, else seconds until retry."""
        now = time.monotonic()
        cutoff = now - limit.window_seconds
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                if len(self._hits) >= _MAX_KEYS:
                    self._evict(now)
                hits = self._hits[key] = deque()
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit.attempts:
                return max(1, math.ceil(hits[0] + limit.window_seconds - now))
            hits.append(now)
            return 0

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def _evict(self, now: float) -> None:
        # Drop keys with no recent activity (anything older than a day).
        stale = [k for k, v in self._hits.items() if not v or v[-1] < now - 86_400]
        for k in stale:
            del self._hits[k]
        if len(self._hits) >= _MAX_KEYS:
            # Still full: drop the oldest half rather than grow without bound.
            for k in sorted(self._hits, key=lambda k: self._hits[k][-1] if self._hits[k] else 0)[: _MAX_KEYS // 2]:
                del self._hits[k]


_limiter = _Limiter()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def enforce(*checks: tuple[str, Limit]) -> None:
    """Apply every (key, limit) check; raise 429 with Retry-After if any is exceeded."""
    retry_after = 0
    for key, limit in checks:
        retry_after = max(retry_after, _limiter.hit(key, limit))
    if retry_after:
        # Log the scope only (e.g. "login"): account keys contain email addresses.
        scopes = sorted({key.split(":", 1)[0] for key, _ in checks})
        logger.warning("Rate limit reached (scope=%s, retry_after=%ss)", ",".join(scopes), retry_after)
        minutes = max(1, math.ceil(retry_after / 60))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(retry_after)},
        )


def clear(key: str) -> None:
    """Forget the failures for a key, e.g. an account after a successful sign-in."""
    _limiter.reset(key)


def account_key(scope: str, value: str) -> str:
    return f"{scope}:acct:{value.strip().lower()}"


def ip_key(scope: str, request: Request) -> str:
    return f"{scope}:ip:{client_ip(request)}"
