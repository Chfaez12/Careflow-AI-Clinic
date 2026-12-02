"""Security headers for every API response.

The API only returns JSON, CSV and PDF, so its content security policy forbids
loading anything at all. That stops a response from ever being rendered as a
page that runs scripts, framed by another site, or MIME-sniffed into something
else. FastAPI's own /docs and /redoc pages load scripts from a CDN, so they get
the other headers but not the strict policy.
"""

from app.core.config import settings

_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")

_COMMON = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
]
_STRICT_CSP = (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
# HTTPS-only for a year, outside local development (same rule as Secure cookies).
_HSTS = (b"strict-transport-security", b"max-age=31536000; includeSubDomains")


def _use_hsts() -> bool:
    return settings.environment.lower() not in {"development", "local", "test"}


class SecurityHeadersMiddleware:
    """Plain ASGI middleware; WebSocket and lifespan traffic pass through untouched."""

    def __init__(self, app):
        self.app = app
        self.hsts = _use_hsts()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_docs = scope.get("path", "").startswith(_DOCS_PATHS)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                extra = list(_COMMON)
                if not is_docs:
                    extra.append(_STRICT_CSP)
                if self.hsts:
                    extra.append(_HSTS)
                headers.extend(h for h in extra if h[0] not in present)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
