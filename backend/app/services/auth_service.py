import logging
import asyncio
import time

import httpx
from fastapi import HTTPException, status
import jwt
from supabase import create_client
from supabase.lib.client_options import SyncClientOptions

from app.core.config import settings

logger = logging.getLogger(__name__)


_JWKS_TTL_SECONDS = 300
_ALLOWED_SUPABASE_JWT_ALGORITHMS = {"ES256", "RS256"}
_jwks_keys: list[dict] = []
_jwks_expires_at = 0.0
_jwks_last_forced_refresh = 0.0
_jwks_lock = asyncio.Lock()


async def auth_request(
    path: str,
    *,
    method: str = "POST",
    payload: dict | None = None,
    access_token: str | None = None,
    params: dict | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict:
    headers = {"apikey": settings.supabase_publishable_key,"Content-Type": "application/json"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    url = f"{settings.supabase_url.rstrip('/')}/auth/v1/{path.lstrip('/')}"

    try:
        if client is not None:
            # Reuse the caller's connection (see verify_totp_code).
            response = await client.request(method, url, headers=headers, params=params, json=payload)
        else:
            async with httpx.AsyncClient(timeout=15.0) as own_client:
                response = await own_client.request(method, url, headers=headers, params=params, json=payload)
    except httpx.RequestError as exc:
        logger.error("Supabase Auth unreachable (%s %s: %s)", method, path.split("?")[0], type(exc).__name__)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Authentication service is temporarily unavailable.") from exc

    try:
        data = response.json() if response.content else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}

    if not response.is_success:
        message = (data.get("msg") or data.get("message") or data.get("error_description")
                   or data.get("error") or "Authentication request failed.")
        mapped_status = response.status_code
        if mapped_status == 429 and "email rate limit" in str(message).lower():
            # Supabase's built-in email sender allows only a few emails per hour. Set up
            # custom SMTP in Supabase (Authentication > Emails) to raise it.
            logger.warning("Supabase email rate limit reached (%s %s)", method, path.split("?")[0])
            message = ("We couldn't send the email right now because too many emails were sent "
                       "recently. Please try again in a little while.")
        if mapped_status >= 500:
            logger.error("Supabase Auth error (%s %s -> %s)", method, path.split("?")[0], response.status_code)
            mapped_status = status.HTTP_502_BAD_GATEWAY
            message = "Authentication service returned an error."
        raise HTTPException(status_code=mapped_status, detail=message)

    return data if isinstance(data, dict) else {}


async def verify_totp_code(factor_id: str, code: str, access_token: str) -> dict:
    """Create a TOTP challenge and verify the code in one step, over one connection.

    Supabase rejects a verification whose request IP differs from the IP that
    created the challenge ("Challenge and verify IP addresses mismatch"). When the
    challenge was created earlier (when the QR code was shown, or at sign-in) and
    verified minutes later, the server's outgoing IP could change in between, for
    example IPv4 vs IPv6 or a rotating ISP address. Doing both calls back-to-back
    on the same connection guarantees they share an IP. A TOTP challenge sends
    nothing to the user, so creating it here does not weaken verification; the
    six-digit code is still checked by Supabase.
    """
    async with httpx.AsyncClient(timeout=15.0) as client:
        challenge = await auth_request(
            f"factors/{factor_id}/challenge", access_token=access_token, client=client
        )
        challenge_id = challenge.get("id")
        if not challenge_id:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                                detail="Could not start authenticator verification.")
        return await auth_request(
            f"factors/{factor_id}/verify",
            payload={"challenge_id": challenge_id, "code": code},
            access_token=access_token,
            client=client,
        )


async def get_supabase_user(access_token: str) -> dict:
    """Validate an access JWT locally using cached Supabase signing keys.

    Supabase access tokens are signed JWTs. Fetching `/auth/v1/user` for every
    protected API request added an external network round trip to every call.
    A short-lived JWKS cache preserves signature, issuer, audience, and expiry
    validation while avoiding those repeated requests.
    """
    global _jwks_keys, _jwks_expires_at, _jwks_last_forced_refresh

    try:
        header = jwt.get_unverified_header(access_token)
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired session.") from exc

    algorithm = header.get("alg")
    key_id = header.get("kid")
    if algorithm not in _ALLOWED_SUPABASE_JWT_ALGORITHMS or not isinstance(key_id, str):
        raise HTTPException(status_code=401, detail="Unsupported or invalid session token.")

    async def fetch_jwks(*, force: bool = False) -> list[dict]:
        global _jwks_keys, _jwks_expires_at, _jwks_last_forced_refresh
        if not force and _jwks_keys and time.monotonic() < _jwks_expires_at:
            return _jwks_keys
        if force and _jwks_keys and time.monotonic() - _jwks_last_forced_refresh < 30:
            return _jwks_keys
        async with _jwks_lock:
            if not force and _jwks_keys and time.monotonic() < _jwks_expires_at:
                return _jwks_keys
            if force and _jwks_keys and time.monotonic() - _jwks_last_forced_refresh < 30:
                return _jwks_keys
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    response = await client.get(settings.jwt_jwks_url)
                response.raise_for_status()
                key_set = response.json()
                keys = key_set.get("keys") if isinstance(key_set, dict) else None
                if not isinstance(keys, list) or not keys:
                    raise ValueError("JWKS response did not contain signing keys")
            except (httpx.HTTPError, ValueError) as exc:
                logger.error("Could not load Supabase signing keys (%s)", type(exc).__name__)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication signing keys are temporarily unavailable.",
                ) from exc
            _jwks_keys = keys
            _jwks_expires_at = time.monotonic() + _JWKS_TTL_SECONDS
            if force:
                _jwks_last_forced_refresh = time.monotonic()
            return _jwks_keys

    keys = await fetch_jwks()
    jwk_data = next((key for key in keys if key.get("kid") == key_id), None)
    if jwk_data is None:
        # Refresh once to pick up a rotated Supabase signing key.
        keys = await fetch_jwks(force=True)
        jwk_data = next((key for key in keys if key.get("kid") == key_id), None)
    if jwk_data is None or (jwk_data.get("alg") and jwk_data["alg"] != algorithm):
        raise HTTPException(status_code=401, detail="Invalid or expired session.")

    try:
        signing_key = jwt.PyJWK.from_dict(jwk_data, algorithm=algorithm).key
        claims = jwt.decode(
            access_token,
            signing_key,
            algorithms=sorted(_ALLOWED_SUPABASE_JWT_ALGORITHMS),
            audience="authenticated",
            issuer=f"{settings.supabase_url.rstrip('/')}/auth/v1",
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired session.") from exc

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise HTTPException(status_code=401, detail="Invalid authenticated user.")
    return {**claims, "id": subject}


def _admin_client():
    return create_client(
        settings.supabase_url,
        settings.supabase_secret_key.get_secret_value(),
        options=SyncClientOptions(auto_refresh_token=False, persist_session=False),
    )


def _extract_admin_user(result) -> dict:
    user = getattr(result, "user", None)
    if user is None:
        data = getattr(result, "data", None)
        user = getattr(data, "user", None)
    if user is None and isinstance(result, dict):
        user = result.get("user", result)
    if user is None:
        raise HTTPException(status_code=502, detail="Supabase Auth returned no user record.")
    if hasattr(user, "model_dump"):
        return user.model_dump(mode="json")
    if hasattr(user, "dict"):
        return user.dict()
    return dict(user)


async def invite_auth_user(email: str, *, full_name: str, redirect_to: str) -> dict:
    """Invite an account using Supabase's server-only Auth Admin API."""
    def invite():
        result = _admin_client().auth.admin.invite_user_by_email(
            email,
            options={"data": {"full_name": full_name}, "redirect_to": redirect_to},
        )
        return _extract_admin_user(result)

    try:
        return await asyncio.to_thread(invite)
    except HTTPException:
        raise
    except Exception as exc:
        message = getattr(exc, "message", None) or str(exc)
        message = str(message).strip()
        error_code = str(getattr(exc, "code", "") or "").strip()
        upstream_status = getattr(exc, "status", None)
        combined = f"{error_code} {message}".lower()

        if upstream_status == 429 or "rate limit" in combined or "too many requests" in combined:
            raise HTTPException(
                status_code=429,
                detail="Supabase email invitation limit reached. Wait before sending another invite.",
            ) from exc
        if "redirect" in combined and ("allow" in combined or "url" in combined):
            raise HTTPException(
                status_code=400,
                detail="Supabase rejected the invitation redirect URL. Add the configured frontend URL to Supabase Auth's allowed redirect URLs.",
            ) from exc
        if "already registered" in combined or "already exists" in combined or error_code == "email_exists":
            raise HTTPException(
                status_code=409,
                detail="This email already has a Supabase Auth account. Sign in with that account or resolve its existing CareFlow profile before inviting it.",
            ) from exc
        if upstream_status in {401, 403}:
            raise HTTPException(
                status_code=502,
                detail="Supabase rejected the Auth Admin request. Verify SUPABASE_SECRET_KEY is the project's server-side secret key.",
            ) from exc
        if message:
            # Supabase Auth error messages do not include the configured API key.
            safe_message = message[:300]
            raise HTTPException(
                status_code=502,
                detail=f"Supabase invitation failed: {safe_message}",
            ) from exc
        raise HTTPException(
            status_code=502,
            detail="Supabase invitation failed without an Auth error message. Check the backend's Supabase URL, server-side key, and email provider configuration.",
        ) from exc


async def delete_auth_user(user_id: str) -> None:
    """Best-effort cleanup if local account provisioning fails."""
    def delete():
        _admin_client().auth.admin.delete_user(user_id)

    try:
        await asyncio.to_thread(delete)
    except Exception:
        return


# ---------------------------------------------------------------------------
# Platform-owner account tools (Supabase Auth Admin API, server-side only)
# ---------------------------------------------------------------------------

def _admin_error(action: str, exc: Exception) -> HTTPException:
    message = str(getattr(exc, "message", None) or exc).strip()[:300]
    logger.error("Supabase admin call failed: could not %s (%s)", action, type(exc).__name__)
    return HTTPException(status_code=502, detail=f"Supabase could not {action}: {message or type(exc).__name__}")


async def delete_auth_mfa_factors(user_id: str) -> int:
    """Remove every MFA factor of a user (lost authenticator). Returns how many were removed."""
    def run() -> int:
        admin = _admin_client().auth.admin
        factors = admin.mfa.list_factors({"user_id": user_id})
        items = getattr(factors, "factors", factors) or []
        removed = 0
        for factor in items:
            factor_id = getattr(factor, "id", None) or (factor.get("id") if isinstance(factor, dict) else None)
            if factor_id:
                admin.mfa.delete_factor({"id": str(factor_id), "user_id": user_id})
                removed += 1
        return removed

    try:
        return await asyncio.to_thread(run)
    except HTTPException:
        raise
    except Exception as exc:
        raise _admin_error("reset two-step verification", exc) from exc


async def set_auth_user_banned(user_id: str, banned: bool) -> None:
    """Block (or unblock) sign-in and token refresh for a user at Supabase Auth."""
    def run() -> None:
        # About 100 years; "none" lifts the ban.
        _admin_client().auth.admin.update_user_by_id(user_id, {"ban_duration": "876000h" if banned else "none"})

    try:
        await asyncio.to_thread(run)
    except Exception as exc:
        raise _admin_error("update sign-in access", exc) from exc
