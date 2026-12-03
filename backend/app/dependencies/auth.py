from dataclasses import dataclass
from uuid import UUID

from fastapi import Cookie, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.clinic import Clinic
from app.models.clinic_membership import ClinicMembership
from app.models.clinic_subscription import ClinicSubscription
from app.models.user import UserProfile
from app.services.auth_service import get_supabase_user
from app.services.subscription_access import subscription_grants_access


bearer_scheme = HTTPBearer(auto_error=False)
ACCESS_COOKIE = "careflow_access_token"


@dataclass
class AuthContext:
    user: UserProfile
    memberships: list[ClinicMembership]
    db: Session
    access_token: str


async def get_current_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    access_cookie: str | None = Cookie(default=None, alias=ACCESS_COOKIE),
    db: Session = Depends(get_db),
) -> AuthContext:
    return await _resolve_context(credentials, access_cookie, db, enforce_mfa=True)


async def get_mfa_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    access_cookie: str | None = Cookie(default=None, alias=ACCESS_COOKIE),
    db: Session = Depends(get_db),
) -> AuthContext:
    """Authenticate an AAL1 session only for the MFA challenge/verify endpoints."""
    return await _resolve_context(credentials, access_cookie, db, enforce_mfa=False)


async def _resolve_context(credentials, access_cookie, db, *, enforce_mfa: bool) -> AuthContext:
    access_token = (
        credentials.credentials
        if credentials is not None and credentials.scheme.lower() == "bearer"
        else access_cookie
    )
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    auth_user = await get_supabase_user(access_token)
    try:
        user_id = UUID(auth_user["id"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user.") from exc

    # The database calls below are blocking. Run them in the worker thread pool so one
    # slow query does not stall every other request on the event loop.
    return await run_in_threadpool(
        _load_context, db, user_id, auth_user, access_token, enforce_mfa
    )


def _load_context(db, user_id: UUID, auth_user: dict, access_token: str, enforce_mfa: bool) -> AuthContext:
    # One query for the profile and all of its memberships (previously two round trips).
    rows = (
        db.query(UserProfile, ClinicMembership)
        .outerjoin(ClinicMembership, ClinicMembership.user_id == UserProfile.id)
        .filter(UserProfile.id == user_id)
        .all()
    )
    profile = rows[0][0] if rows else None
    if profile is None:
        raise HTTPException(status_code=403, detail="CareFlow account is not provisioned.")
    if profile.deleted_at is not None:
        raise HTTPException(status_code=403, detail="This CareFlow account has been deleted.")
    if not profile.is_active:
        raise HTTPException(status_code=403, detail="This CareFlow account is disabled.")
    if enforce_mfa and profile.mfa_enabled and auth_user.get("aal") != "aal2":
        raise HTTPException(
            status_code=403,
            detail={"code": "mfa_required", "message": "Verify your authenticator code to continue."},
        )

    memberships = [membership for _, membership in rows if membership is not None]
    return AuthContext(
        user=profile,
        memberships=memberships,
        db=db,
        access_token=access_token,
    )


def require_platform_admin(context: AuthContext = Depends(get_current_context)) -> AuthContext:
    if not context.user.is_super_admin:
        raise HTTPException(status_code=403, detail="Super admin role required.")
    return context


def require_clinic_role(*roles: str, subscription_required: bool = True):
    def dependency(
        clinic_id: UUID,
        context: AuthContext = Depends(get_current_context),
    ) -> AuthContext:
        if context.user.is_super_admin:
            return context

        # One query for the clinic and its subscription (previously two round trips).
        row = (
            context.db.query(Clinic, ClinicSubscription)
            .outerjoin(ClinicSubscription, ClinicSubscription.clinic_id == Clinic.id)
            .filter(Clinic.id == clinic_id)
            .one_or_none()
        )
        clinic, subscription = row if row is not None else (None, None)
        if clinic is not None and clinic.suspended_at is not None and clinic.deleted_at is None:
            raise HTTPException(
                status_code=403,
                detail={"code": "clinic_suspended",
                        "message": "This clinic's CareFlow workspace is suspended. Please contact the clinic."},
            )
        if clinic is None or not clinic.is_active:
            raise HTTPException(status_code=404, detail="Clinic not found or inactive.")

        membership = next(
            (
                item for item in context.memberships
                if item.clinic_id == clinic_id and item.status == "active"
            ),
            None,
        )
        if membership is None or membership.role not in roles:
            raise HTTPException(status_code=403, detail="You do not have access to this clinic action.")
        if subscription_required:
            if not subscription_grants_access(subscription):
                raise HTTPException(
                    status_code=402,
                    detail={
                        "code": "subscription_required",
                        "message": "An active clinic subscription is required to use this workspace.",
                    },
                )
        return context

    return dependency
