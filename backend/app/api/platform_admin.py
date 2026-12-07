"""Super-admin endpoints for tenant and account administration."""

import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func

from app.core.config import settings
from app.dependencies.auth import AuthContext, require_platform_admin
from app.models.appointment import Appointment
from app.models.audit_event import AuditEvent
from app.models.clinic import Clinic
from app.models.clinic_membership import ClinicMembership
from app.models.outbox_event import OutboxEvent
from app.models.patient import Patient
from app.models.platform_announcement import PlatformAnnouncement
from app.models.platform_audit_event import PlatformAuditEvent
from app.models.stripe_webhook_event import StripeWebhookEvent
from app.models.user import UserProfile
from app.models.visit import Visit
from app.models.visit_scribe_session import VisitScribeSession
from app.repositories.clinics import ClinicRepository
from app.repositories.memberships import MembershipRepository
from app.repositories.platform_subscriptions import PlatformSubscriptionRepository
from app.repositories.subscriptions import SubscriptionRepository
from app.repositories.users import UserRepository
from app.schemas.admin import (
    AnnouncementCreate,
    ClinicFeaturesUpdate,
    ClinicSuspendRequest,
    ClinicTrialRequest,
    ConfirmUserRequest,
    DeleteClinicRequest,
)
from app.services.account_service import membership_data, profile_data
from app.services.appointment_outcomes import SWEEPER_STATE
from app.services.auth_service import (
    auth_request,
    delete_auth_mfa_factors,
    invite_auth_user,
    set_auth_user_banned,
)
from app.services.notification_service import notify_platform_admins
from app.services.platform_audit import record_platform_action
from app.services.subscription_access import effective_status, is_manual_trial


router = APIRouter(prefix="/auth/platform", tags=["Platform Administration"])
logger = logging.getLogger(__name__)


@router.get("/users")
def list_users(
    search: str | None = Query(default=None, max_length=150),
    is_active: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: AuthContext = Depends(require_platform_admin),
):
    users = UserRepository(context.db).list_all(
        search=search, is_active=is_active, limit=limit, offset=offset
    )
    clinics_by_user: dict[UUID, list[dict]] = {}
    if users:
        rows = (
            context.db.query(ClinicMembership, Clinic.name)
            .join(Clinic, Clinic.id == ClinicMembership.clinic_id)
            .filter(ClinicMembership.user_id.in_([user.id for user in users]))
            .all()
        )
        for membership, clinic_name in rows:
            clinics_by_user.setdefault(membership.user_id, []).append({
                "clinic_id": membership.clinic_id,
                "clinic_name": clinic_name,
                "role": membership.role,
                "status": membership.status,
            })
    return [{**profile_data(user), "clinics": clinics_by_user.get(user.id, [])} for user in users]


@router.get("/users/{user_id}")
def get_user(user_id: UUID, context: AuthContext = Depends(require_platform_admin)):
    user = UserRepository(context.db).get(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    memberships = MembershipRepository(context.db).list_for_user(user.id)
    clinic_names = {
        clinic.id: clinic.name
        for clinic in context.db.query(Clinic).filter(Clinic.id.in_([item.clinic_id for item in memberships])).all()
    } if memberships else {}
    return {
        "profile": {
            **profile_data(user),
            "mfa_enabled": user.mfa_enabled,
            "suspended_by_clinic_id": user.suspended_by_clinic_id,
        },
        "memberships": [
            {**membership_data(item), "clinic": {"id": item.clinic_id, "name": clinic_names.get(item.clinic_id)}}
            for item in memberships
        ],
    }


@router.get("/clinics")
def list_clinics(
    search: str | None = Query(default=None, max_length=150),
    is_active: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: AuthContext = Depends(require_platform_admin),
):
    clinics = ClinicRepository(context.db).list_all(
        search=search, is_active=is_active, limit=limit, offset=offset
    )
    return [
        {
            "id": clinic.id,
            "name": clinic.name,
            "slug": clinic.slug,
            "email": clinic.email,
            "is_active": clinic.is_active,
            "deleted_at": clinic.deleted_at,
            "suspended_at": clinic.suspended_at,
        }
        for clinic in clinics
    ]


@router.get("/clinics/{clinic_id}")
def get_clinic(clinic_id: UUID, context: AuthContext = Depends(require_platform_admin)):
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    members = MembershipRepository(context.db).list_clinic_members(clinic_id)
    subscription, _ = PlatformSubscriptionRepository(context.db).get_for_clinic(clinic_id)
    return {
        "id": clinic.id,
        "name": clinic.name,
        "slug": clinic.slug,
        "email": clinic.email,
        "phone": clinic.phone,
        "timezone": clinic.timezone,
        "is_active": clinic.is_active,
        "deleted_at": clinic.deleted_at,
        "suspended_at": clinic.suspended_at,
        "suspension_reason": clinic.suspension_reason,
        "created_at": clinic.created_at,
        "member_count": len(members),
        "features": {
            "ai_scribe_enabled": clinic.ai_scribe_enabled,
            "voice_assistant_enabled": clinic.voice_assistant_enabled,
        },
        "subscription": {
            "status": effective_status(subscription),
            "manual_trial": is_manual_trial(subscription),
            "plan_interval": subscription.plan_interval,
            "current_period_end": subscription.current_period_end,
            "cancel_at_period_end": subscription.cancel_at_period_end,
            "price_id": subscription.price_id,
        } if subscription else {"status": "not_subscribed"},
    }


@router.get("/clinics/{clinic_id}/members")
def list_clinic_members(
    clinic_id: UUID,
    context: AuthContext = Depends(require_platform_admin),
):
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    return [
        {"profile": profile_data(user), "membership": membership_data(membership)}
        for membership, user in MembershipRepository(context.db).list_clinic_members(clinic_id)
    ]


@router.delete("/clinics/{clinic_id}")
def delete_clinic(
    clinic_id: UUID,
    body: DeleteClinicRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    if body.confirm_clinic_name.strip().casefold() != clinic.name.strip().casefold():
        raise HTTPException(status_code=422, detail="confirm_clinic_name must match the clinic name.")
    if clinic.deleted_at is not None:
        raise HTTPException(status_code=409, detail="This clinic is already deleted.")

    clinic.is_active_before_delete = clinic.is_active
    clinic.is_active = False
    clinic.deleted_at = datetime.now(timezone.utc)
    clinic.deleted_by_user_id = context.user.id
    record_platform_action(
        context.db, actor_user_id=context.user.id, action="platform.clinic.deleted",
        target_type="clinic", target_id=clinic.id, clinic_id=clinic.id, request=request,
    )
    notify_platform_admins(
        context.db, actor_user_id=context.user.id, event_type="platform.clinic.deleted",
        title="Clinic archived", body=f"{clinic.name} was archived.",
        resource_type="clinic", resource_id=clinic.id, target_page="Clinics",
    )
    context.db.commit()
    return {"id": clinic.id, "name": clinic.name, "deleted_at": clinic.deleted_at}


@router.post("/clinics/{clinic_id}/restore")
def restore_clinic(
    clinic_id: UUID,
    body: DeleteClinicRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    if body.confirm_clinic_name.strip().casefold() != clinic.name.strip().casefold():
        raise HTTPException(status_code=422, detail="confirm_clinic_name must match the clinic name.")
    if clinic.deleted_at is None:
        raise HTTPException(status_code=409, detail="This clinic is not deleted.")
    clinic.deleted_at = None
    clinic.deleted_by_user_id = None
    clinic.is_active = clinic.is_active_before_delete if clinic.is_active_before_delete is not None else True
    clinic.is_active_before_delete = None
    record_platform_action(
        context.db, actor_user_id=context.user.id, action="platform.clinic.restored",
        target_type="clinic", target_id=clinic.id, clinic_id=clinic.id, request=request,
    )
    notify_platform_admins(
        context.db, actor_user_id=context.user.id, event_type="platform.clinic.restored",
        title="Clinic restored", body=f"{clinic.name} was restored.",
        resource_type="clinic", resource_id=clinic.id, target_page="Clinics",
    )
    context.db.commit()
    return {"id": clinic.id, "name": clinic.name, "is_active": clinic.is_active}


# ===========================================================================
# Account recovery and access (users)
# ===========================================================================

def _platform_user(context: AuthContext, user_id: UUID, body: ConfirmUserRequest) -> UserProfile:
    user = UserRepository(context.db).get(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if str(body.confirm_email).strip().lower() != user.email.lower():
        raise HTTPException(status_code=422, detail="confirm_email must match the user's email.")
    return user


@router.post("/users/{user_id}/mfa/reset")
async def reset_user_mfa(
    user_id: UUID,
    body: ConfirmUserRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    """Recover a user who lost their authenticator app: remove every MFA factor.

    The user signs in with their password afterwards and can set up a new
    authenticator from Settings.
    """
    user = _platform_user(context, user_id, body)
    if user.id == context.user.id:
        raise HTTPException(status_code=409, detail="Another platform owner must reset your own two-step verification.")
    removed = await delete_auth_mfa_factors(str(user.id))
    user.mfa_enabled = False
    user.mfa_factor_id = None
    user.mfa_pending_factor_id = None
    record_platform_action(
        context.db, actor_user_id=context.user.id, action="platform.user.mfa_reset",
        target_type="user", target_id=user.id, details={"factors_removed": removed, "reason": body.reason},
        request=request,
    )
    context.db.commit()
    return {"user_id": user.id, "mfa_enabled": False, "factors_removed": removed}


@router.post("/users/{user_id}/disable")
async def disable_user(
    user_id: UUID,
    body: ConfirmUserRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    """Block an account everywhere. If it is a clinic admin (owner), its clinics are
    suspended too, which blocks every account tied to them."""
    user = _platform_user(context, user_id, body)
    if user.id == context.user.id:
        raise HTTPException(status_code=409, detail="You cannot disable your own account.")
    if user.is_super_admin:
        raise HTTPException(status_code=409, detail="Platform owner accounts cannot be disabled.")
    if not user.is_active:
        raise HTTPException(status_code=409, detail="This account is already disabled.")
    db = context.db
    owned = _owned_clinics(db, user, suspended=False)
    # Disable the admin first: the clinic suspension then skips it, so reactivating the
    # clinic alone never re-enables an account that was disabled on purpose.
    user.is_active = False
    reason = (body.reason or "").strip()
    to_block = [user]
    clinics_done = []
    for clinic in owned:
        result = _suspend_clinic_accounts(
            db, clinic, reason=f"Clinic admin account disabled{': ' + reason if reason else ''}",
            source=SUSPENDED_BY_OWNER_DISABLED,
        )
        to_block.extend(result["disabled"])
        clinics_done.append({"clinic_id": str(clinic.id), "name": clinic.name,
                             "accounts_disabled": len(result["disabled"]),
                             "skipped_active_in_other_clinic": result["skipped_other_clinic"]})
        record_platform_action(
            db, actor_user_id=context.user.id, action="platform.clinic.suspended",
            target_type="clinic", target_id=clinic.id, clinic_id=clinic.id,
            details={"cause": "clinic admin disabled", "admin_user_id": str(user.id),
                     "accounts_disabled": len(result["disabled"]),
                     "skipped_active_in_other_clinic": result["skipped_other_clinic"]},
            request=request,
        )
    record_platform_action(
        db, actor_user_id=context.user.id, action="platform.user.disabled",
        target_type="user", target_id=user.id,
        details={"reason": reason or None, "clinics_suspended": len(clinics_done)}, request=request,
    )
    db.commit()
    await _set_sign_in_blocked(to_block, True)
    return {
        "user_id": user.id,
        "is_active": False,
        "clinics_suspended": clinics_done,
        "accounts_disabled": len(to_block) - 1,
    }


@router.post("/users/{user_id}/enable")
async def enable_user(
    user_id: UUID,
    body: ConfirmUserRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    """Re-enable an account. Clinics that were suspended because this clinic admin was
    disabled are reactivated, with the accounts that suspension blocked."""
    user = _platform_user(context, user_id, body)
    if user.deleted_at is not None:
        raise HTTPException(status_code=409, detail="This account is deleted; restore it from its clinic first.")
    if user.is_active:
        raise HTTPException(status_code=409, detail="This account is already active.")
    db = context.db
    user.is_active = True
    user.suspended_by_clinic_id = None
    to_unblock = [user]
    reactivated = []
    for clinic in _owned_clinics(db, user, suspended=True):
        users = _reactivate_clinic_accounts(db, clinic)
        to_unblock.extend(users)
        reactivated.append({"clinic_id": str(clinic.id), "name": clinic.name, "accounts_enabled": len(users)})
        record_platform_action(
            db, actor_user_id=context.user.id, action="platform.clinic.reactivated",
            target_type="clinic", target_id=clinic.id, clinic_id=clinic.id,
            details={"cause": "clinic admin enabled", "admin_user_id": str(user.id), "accounts_enabled": len(users)},
            request=request,
        )
    record_platform_action(
        db, actor_user_id=context.user.id, action="platform.user.enabled",
        target_type="user", target_id=user.id,
        details={"reason": body.reason, "clinics_reactivated": len(reactivated)}, request=request,
    )
    db.commit()
    await _set_sign_in_blocked(to_unblock, False)
    return {"user_id": user.id, "is_active": True, "clinics_reactivated": reactivated,
            "accounts_enabled": len(to_unblock) - 1}


@router.post("/users/{user_id}/password-reset")
async def send_user_password_reset(
    user_id: UUID,
    body: ConfirmUserRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    user = _platform_user(context, user_id, body)
    if not user.is_active or user.deleted_at is not None:
        raise HTTPException(status_code=409, detail="Enable this account before sending a password reset.")
    await auth_request(
        "recover",
        payload={"email": user.email},
        params={"redirect_to": f"{settings.frontend_url.rstrip('/')}/auth/reset-password"},
    )
    record_platform_action(
        context.db, actor_user_id=context.user.id, action="platform.user.password_reset_sent",
        target_type="user", target_id=user.id, request=request,
    )
    context.db.commit()
    return {"sent": True}


@router.post("/users/{user_id}/resend-invite")
async def resend_user_invite(
    user_id: UUID,
    body: ConfirmUserRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    user = _platform_user(context, user_id, body)
    if user.email_verified_at is not None:
        raise HTTPException(status_code=409, detail="This user already accepted their invitation. Send a password reset instead.")
    await invite_auth_user(
        user.email, full_name=user.full_name,
        redirect_to=f"{settings.frontend_url.rstrip('/')}/auth/accept-invite",
    )
    record_platform_action(
        context.db, actor_user_id=context.user.id, action="platform.user.invite_resent",
        target_type="user", target_id=user.id, request=request,
    )
    context.db.commit()
    return {"sent": True}


# ===========================================================================
# Clinics: usage, feature switches, trials
# ===========================================================================

def _month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@router.get("/clinics/{clinic_id}/usage")
def get_clinic_usage(clinic_id: UUID, context: AuthContext = Depends(require_platform_admin)):
    """Counts only. Never returns patient names or any clinical content."""
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    db = context.db
    now = datetime.now(timezone.utc)
    month = _month_start(now)
    scribe_seconds = db.query(
        func.coalesce(func.sum(func.extract("epoch", VisitScribeSession.ended_at - VisitScribeSession.started_at)), 0)
    ).filter(
        VisitScribeSession.clinic_id == clinic_id,
        VisitScribeSession.started_at >= month,
        VisitScribeSession.ended_at.isnot(None),
    ).scalar() or 0
    staff_by_role = dict(
        db.query(ClinicMembership.role, func.count(ClinicMembership.id))
        .filter(ClinicMembership.clinic_id == clinic_id, ClinicMembership.status == "active")
        .group_by(ClinicMembership.role).all()
    )
    return {
        "clinic_id": clinic_id,
        "month_start": month,
        "patients": db.query(func.count(Patient.id)).filter(Patient.clinic_id == clinic_id).scalar() or 0,
        "members_by_role": staff_by_role,
        "appointments_this_month": db.query(func.count(Appointment.id)).filter(
            Appointment.clinic_id == clinic_id, Appointment.starts_at >= month).scalar() or 0,
        "visits_this_month": db.query(func.count(Visit.id)).filter(
            Visit.clinic_id == clinic_id, Visit.started_at >= month).scalar() or 0,
        "scribe_sessions_this_month": db.query(func.count(VisitScribeSession.id)).filter(
            VisitScribeSession.clinic_id == clinic_id, VisitScribeSession.started_at >= month).scalar() or 0,
        "scribe_minutes_this_month": round(float(scribe_seconds) / 60, 1),
        "voice_sessions_this_month": db.query(func.count(AuditEvent.id)).filter(
            AuditEvent.clinic_id == clinic_id, AuditEvent.action == "patient.portal.voice_session.started",
            AuditEvent.created_at >= month).scalar() or 0,
        "last_activity_at": db.query(func.max(AuditEvent.created_at)).filter(
            AuditEvent.clinic_id == clinic_id).scalar(),
        "features": {
            "ai_scribe_enabled": clinic.ai_scribe_enabled,
            "voice_assistant_enabled": clinic.voice_assistant_enabled,
        },
    }


@router.patch("/clinics/{clinic_id}/features")
def update_clinic_features(
    clinic_id: UUID,
    body: ClinicFeaturesUpdate,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    changes = {}
    for field in ("ai_scribe_enabled", "voice_assistant_enabled"):
        value = getattr(body, field)
        if value is not None and value != getattr(clinic, field):
            setattr(clinic, field, value)
            changes[field] = value
    if changes:
        record_platform_action(
            context.db, actor_user_id=context.user.id, action="platform.clinic.features_updated",
            target_type="clinic", target_id=clinic.id, clinic_id=clinic.id, details=changes, request=request,
        )
        context.db.commit()
    return {"ai_scribe_enabled": clinic.ai_scribe_enabled, "voice_assistant_enabled": clinic.voice_assistant_enabled}


@router.post("/clinics/{clinic_id}/trial")
def grant_clinic_trial(
    clinic_id: UUID,
    body: ClinicTrialRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    """Give (or extend) a free trial without Stripe. It ends automatically."""
    clinic = ClinicRepository(context.db).get_for_update(clinic_id)
    if clinic is None or clinic.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    record = SubscriptionRepository(context.db).get_or_create(clinic.id)
    if record.stripe_subscription_id and record.status in {"active", "trialing", "past_due", "unpaid"}:
        raise HTTPException(status_code=409, detail="This clinic has a Stripe subscription. Manage its trial in Stripe.")
    now = datetime.now(timezone.utc)
    start = record.current_period_end if is_manual_trial(record) and record.current_period_end and record.current_period_end > now else now
    previous_end = record.current_period_end
    record.status = "trialing"
    record.current_period_end = start + timedelta(days=body.days)
    record.cancel_at_period_end = False
    record_platform_action(
        context.db, actor_user_id=context.user.id, action="platform.clinic.trial_granted",
        target_type="clinic", target_id=clinic.id, clinic_id=clinic.id,
        details={"days": body.days, "trial_ends_at": record.current_period_end.isoformat(),
                 "previous_end": previous_end.isoformat() if previous_end else None, "reason": body.reason},
        request=request,
    )
    context.db.commit()
    return {"status": "trialing", "trial_ends_at": record.current_period_end}


# ===========================================================================
# Platform audit trail
# ===========================================================================

@router.get("/audit-log")
def list_platform_audit_log(
    action: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: AuthContext = Depends(require_platform_admin),
):
    query = (
        context.db.query(PlatformAuditEvent, UserProfile, Clinic)
        .outerjoin(UserProfile, UserProfile.id == PlatformAuditEvent.actor_user_id)
        .outerjoin(Clinic, Clinic.id == PlatformAuditEvent.clinic_id)
    )
    if action:
        query = query.filter(PlatformAuditEvent.action.ilike(f"%{action.strip()}%"))
    rows = query.order_by(PlatformAuditEvent.created_at.desc()).offset(offset).limit(limit + 1).all()
    items = [
        {
            "id": event.id,
            "created_at": event.created_at,
            "action": event.action,
            "target_type": event.target_type,
            "target_id": event.target_id,
            "clinic_id": event.clinic_id,
            "clinic_name": clinic.name if clinic else None,
            "actor_user_id": event.actor_user_id,
            "actor_name": actor.full_name if actor else None,
            "actor_email": actor.email if actor else None,
            "details": event.details,
            "ip_address": event.ip_address,
        }
        for event, actor, clinic in rows[:limit]
    ]
    return {"items": items, "has_more": len(rows) > limit}


# ===========================================================================
# System health
# ===========================================================================

@router.get("/health")
def platform_health(context: AuthContext = Depends(require_platform_admin)):
    db = context.db
    now = datetime.now(timezone.utc)
    day_ago = now - timedelta(hours=24)
    oldest_pending = db.query(func.min(OutboxEvent.created_at)).filter(OutboxEvent.status == "pending").scalar()
    sweeper_last = SWEEPER_STATE.get("last_run_at")
    return {
        "checked_at": now,
        "integrations": {
            "stripe": bool(settings.stripe_secret_key and settings.stripe_webhook_secret),
            "voice_assistant": bool(settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret),
            "ai_scribe": bool(settings.scribe_livekit_url and settings.scribe_livekit_api_key
                              and settings.scribe_livekit_api_secret and settings.scribe_ingest_token),
        },
        "stripe_webhooks": {
            "last_received_at": db.query(func.max(StripeWebhookEvent.processed_at)).scalar(),
            "received_last_24h": db.query(func.count(StripeWebhookEvent.id)).filter(
                StripeWebhookEvent.processed_at >= day_ago).scalar() or 0,
        },
        "outbox": {
            "pending": db.query(func.count(OutboxEvent.id)).filter(OutboxEvent.status == "pending").scalar() or 0,
            "failed": db.query(func.count(OutboxEvent.id)).filter(OutboxEvent.status == "failed").scalar() or 0,
            "oldest_pending_at": oldest_pending,
        },
        "ai_scribe_last_24h": {
            "sessions": db.query(func.count(VisitScribeSession.id)).filter(
                VisitScribeSession.started_at >= day_ago).scalar() or 0,
            "failed_to_start": db.query(func.count(VisitScribeSession.id)).filter(
                VisitScribeSession.started_at >= day_ago, VisitScribeSession.status == "failed").scalar() or 0,
            "no_drafts_created": db.query(func.count(VisitScribeSession.id)).filter(
                VisitScribeSession.started_at >= day_ago,
                VisitScribeSession.draft_generation_status == "not_available").scalar() or 0,
        },
        "no_show_sweeper": {
            "last_run_at": sweeper_last,
            "healthy": bool(sweeper_last and (now - sweeper_last) < timedelta(minutes=5)
                            and not SWEEPER_STATE.get("last_error")),
            "last_error": SWEEPER_STATE.get("last_error"),
        },
    }


# ===========================================================================
# Announcements
# ===========================================================================

def _announcement_data(item: PlatformAnnouncement) -> dict:
    return {
        "id": item.id, "message": item.message, "level": item.level,
        "starts_at": item.starts_at, "ends_at": item.ends_at,
        "is_active": item.is_active, "created_at": item.created_at,
    }


@router.get("/announcements")
def list_announcements(context: AuthContext = Depends(require_platform_admin)):
    items = context.db.query(PlatformAnnouncement).order_by(PlatformAnnouncement.created_at.desc()).limit(50).all()
    return [_announcement_data(item) for item in items]


@router.post("/announcements", status_code=201)
def create_announcement(
    body: AnnouncementCreate,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    now = datetime.now(timezone.utc)
    starts_at = body.starts_at or now
    if starts_at.tzinfo is None or (body.ends_at is not None and body.ends_at.tzinfo is None):
        raise HTTPException(status_code=422, detail="Announcement times must include a timezone.")
    if body.ends_at is not None and body.ends_at <= starts_at:
        raise HTTPException(status_code=422, detail="The end time must be after the start time.")
    item = PlatformAnnouncement(
        message=body.message.strip(), level=body.level, starts_at=starts_at,
        ends_at=body.ends_at, is_active=True, created_by_user_id=context.user.id,
    )
    context.db.add(item)
    context.db.flush()
    record_platform_action(
        context.db, actor_user_id=context.user.id, action="platform.announcement.created",
        target_type="announcement", target_id=item.id, details={"level": body.level}, request=request,
    )
    context.db.commit()
    return _announcement_data(item)


@router.post("/announcements/{announcement_id}/end")
def end_announcement(
    announcement_id: UUID,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    item = context.db.get(PlatformAnnouncement, announcement_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Announcement not found.")
    item.is_active = False
    record_platform_action(
        context.db, actor_user_id=context.user.id, action="platform.announcement.ended",
        target_type="announcement", target_id=item.id, request=request,
    )
    context.db.commit()
    return _announcement_data(item)


# ===========================================================================
# Clinic suspension: the clinic and every staff account in it
# ===========================================================================

SUSPENDED_BY_PLATFORM = "platform"           # "Suspend clinic" button
SUSPENDED_BY_OWNER_DISABLED = "owner_disabled"  # its clinic admin's account was disabled


def _confirmed_clinic(context: AuthContext, clinic_id: UUID, confirm_name: str) -> Clinic:
    clinic = ClinicRepository(context.db).get_for_update(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    if confirm_name.strip().casefold() != clinic.name.strip().casefold():
        raise HTTPException(status_code=422, detail="confirm_clinic_name must match the clinic name.")
    return clinic


def _suspend_clinic_accounts(db, clinic: Clinic, *, reason: str | None, source: str) -> dict:
    """Turn the clinic off and disable every account tied to it (staff and patients).

    Skipped: platform owners, accounts already disabled (so reactivating never
    re-enables them), and people who also belong to another active clinic (banning
    them would cut them off there too; they still lose access to this clinic).
    Disabled accounts are marked with this clinic, so reactivation re-enables
    exactly them. The caller commits, then blocks sign-in at Supabase.
    """
    clinic.suspended_at = datetime.now(timezone.utc)
    clinic.suspension_reason = (reason or "").strip()[:500] or None
    clinic.suspension_source = source
    clinic.is_active = False
    db.flush()  # so the "active elsewhere" check below no longer counts this clinic

    members = {user.id: user for _, user in MembershipRepository(db).list_clinic_members(clinic.id)}
    disabled, skipped_other_clinic, skipped = [], 0, 0
    for user in members.values():
        if user.is_super_admin or not user.is_active or user.deleted_at is not None:
            skipped += 1
            continue
        active_elsewhere = (
            db.query(ClinicMembership.id)
            .join(Clinic, Clinic.id == ClinicMembership.clinic_id)
            .filter(
                ClinicMembership.user_id == user.id,
                ClinicMembership.clinic_id != clinic.id,
                ClinicMembership.status == "active",
                Clinic.is_active.is_(True),
                Clinic.deleted_at.is_(None),
            )
            .first()
        )
        if active_elsewhere:
            skipped_other_clinic += 1
            continue
        user.is_active = False
        user.suspended_by_clinic_id = clinic.id
        disabled.append(user)
    return {"disabled": disabled, "skipped_other_clinic": skipped_other_clinic, "skipped": skipped}


def _reactivate_clinic_accounts(db, clinic: Clinic) -> list[UserProfile]:
    """Turn the clinic back on and re-enable exactly the accounts its suspension disabled."""
    clinic.suspended_at = None
    clinic.suspension_reason = None
    clinic.suspension_source = None
    if clinic.deleted_at is None:
        clinic.is_active = True
    users = db.query(UserProfile).filter(UserProfile.suspended_by_clinic_id == clinic.id).all()
    for user in users:
        user.suspended_by_clinic_id = None
        if user.deleted_at is None:
            user.is_active = True
    return users


async def _set_sign_in_blocked(users: list[UserProfile], blocked: bool, clinic_id: UUID | None = None) -> int:
    """Block or unblock sign-in at Supabase. CareFlow itself already enforces is_active
    on every request, so a failure here is logged, not fatal. Returns the failure count."""
    failed = 0
    for user in users:
        if user.deleted_at is not None:
            continue
        try:
            await set_auth_user_banned(str(user.id), blocked)
        except HTTPException:
            failed += 1
    if failed:
        logger.warning(
            "Supabase sign-in %s failed for %d account(s) (clinic=%s); CareFlow still enforces the change",
            "block" if blocked else "unblock", failed, clinic_id or "-",
        )
    return failed


def _owned_clinics(db, user: UserProfile, *, suspended: bool) -> list[Clinic]:
    """Clinics where this account is an active clinic admin (owner)."""
    query = (
        db.query(Clinic)
        .join(ClinicMembership, ClinicMembership.clinic_id == Clinic.id)
        .filter(
            ClinicMembership.user_id == user.id,
            ClinicMembership.role == "clinic_admin",
            ClinicMembership.status == "active",
            Clinic.deleted_at.is_(None),
        )
    )
    if suspended:
        query = query.filter(Clinic.suspended_at.isnot(None), Clinic.suspension_source == SUSPENDED_BY_OWNER_DISABLED)
    else:
        query = query.filter(Clinic.suspended_at.is_(None))
    return query.with_for_update(of=Clinic).all()


@router.post("/clinics/{clinic_id}/suspend")
async def suspend_clinic(
    clinic_id: UUID,
    body: ClinicSuspendRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    """Turn the clinic off and block every account tied to it (staff and patients)."""
    clinic = _confirmed_clinic(context, clinic_id, body.confirm_clinic_name)
    if clinic.deleted_at is not None:
        raise HTTPException(status_code=409, detail="This clinic is deleted. Restore it before suspending it.")
    if clinic.suspended_at is not None:
        raise HTTPException(status_code=409, detail="This clinic is already suspended.")
    db = context.db
    result = _suspend_clinic_accounts(db, clinic, reason=body.reason, source=SUSPENDED_BY_PLATFORM)
    record_platform_action(
        db, actor_user_id=context.user.id, action="platform.clinic.suspended",
        target_type="clinic", target_id=clinic.id, clinic_id=clinic.id,
        details={
            "reason": clinic.suspension_reason,
            "accounts_disabled": len(result["disabled"]),
            "skipped_active_in_other_clinic": result["skipped_other_clinic"],
            "skipped_already_disabled_or_owner": result["skipped"],
        },
        request=request,
    )
    notify_platform_admins(
        db, actor_user_id=context.user.id, event_type="platform.clinic.suspended",
        title="Clinic suspended", body=f"{clinic.name} was suspended with {len(result['disabled'])} accounts.",
        resource_type="clinic", resource_id=clinic.id, target_page="Clinics",
    )
    db.commit()
    failed = await _set_sign_in_blocked(result["disabled"], True, clinic.id)
    return {
        "clinic_id": clinic.id,
        "suspended_at": clinic.suspended_at,
        "accounts_disabled": len(result["disabled"]),
        "skipped_active_in_other_clinic": result["skipped_other_clinic"],
        "skipped_already_disabled_or_owner": result["skipped"],
        "sign_in_block_failed": failed,
    }


@router.post("/clinics/{clinic_id}/reactivate")
async def reactivate_clinic(
    clinic_id: UUID,
    body: ClinicSuspendRequest,
    request: Request,
    context: AuthContext = Depends(require_platform_admin),
):
    """Turn the clinic back on and re-enable exactly the accounts its suspension disabled."""
    clinic = _confirmed_clinic(context, clinic_id, body.confirm_clinic_name)
    if clinic.suspended_at is None:
        raise HTTPException(status_code=409, detail="This clinic is not suspended.")
    db = context.db
    users = _reactivate_clinic_accounts(db, clinic)
    record_platform_action(
        db, actor_user_id=context.user.id, action="platform.clinic.reactivated",
        target_type="clinic", target_id=clinic.id, clinic_id=clinic.id,
        details={"accounts_enabled": len(users), "reason": (body.reason or "").strip() or None},
        request=request,
    )
    notify_platform_admins(
        db, actor_user_id=context.user.id, event_type="platform.clinic.reactivated",
        title="Clinic reactivated", body=f"{clinic.name} was reactivated.",
        resource_type="clinic", resource_id=clinic.id, target_page="Clinics",
    )
    db.commit()
    failed = await _set_sign_in_blocked(users, False, clinic.id)
    return {"clinic_id": clinic.id, "is_active": clinic.is_active,
            "accounts_enabled": len(users), "sign_in_unblock_failed": failed}
