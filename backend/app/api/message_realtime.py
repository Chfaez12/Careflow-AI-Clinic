"""Authenticated WebSocket updates for clinic and staff message threads."""

from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.config import settings
from app.db import SessionLocal
from app.repositories.clinics import ClinicRepository
from app.repositories.memberships import MembershipRepository
from app.repositories.staff_members import StaffMemberRepository
from app.repositories.subscriptions import SubscriptionRepository
from app.repositories.users import UserRepository
from app.services.auth_service import get_supabase_user
from app.services.message_realtime import message_realtime_hub, send_message_events


router = APIRouter(tags=["Message Realtime"])
ACCESS_COOKIE = "careflow_access_token"
STAFF_ROLES = {"clinic_admin", "doctor", "nurse", "receptionist", "billing_staff"}


@router.websocket("/auth/clinics/{clinic_id}/messages/live")
async def live_messages(websocket: WebSocket, clinic_id: UUID):
    await websocket.accept()

    origin = websocket.headers.get("origin")
    allowed_origins = {
        item.strip().rstrip("/")
        for item in settings.cors_origins.split(",")
        if item.strip()
    }
    if origin and origin.rstrip("/") not in allowed_origins:
        await websocket.close(code=4403, reason="Origin is not allowed.")
        return

    token = websocket.cookies.get(ACCESS_COOKIE)
    if not token:
        await websocket.close(code=4401, reason="Authentication required.")
        return
    try:
        claims = await get_supabase_user(token)
        user_id = UUID(claims["id"])
    except Exception:
        await websocket.close(code=4401, reason="Invalid or expired session.")
        return

    with SessionLocal() as db:
        profile = UserRepository(db).get(user_id)
        clinic = ClinicRepository(db).get(clinic_id)
        memberships = MembershipRepository(db).list_for_user(user_id)
        membership = next(
            (
                row for row in memberships
                if row.clinic_id == clinic_id and row.status == "active"
            ),
            None,
        )
        allowed = bool(
            profile and profile.is_active and profile.deleted_at is None
            and (not profile.mfa_enabled or claims.get("aal") == "aal2")
            and clinic and clinic.is_active and membership
        )
        if allowed:
            subscription = SubscriptionRepository(db).get_for_clinic(clinic_id)
            allowed = bool(subscription and subscription.status in {"active", "trialing"})
        if allowed and membership.role == "patient":
            allowed = membership.patient_id is not None
        elif allowed and membership.role in STAFF_ROLES:
            staff = StaffMemberRepository(db).get_for_user(clinic_id, user_id)
            allowed = bool(staff and staff.is_active and staff.role == membership.role)
        else:
            allowed = False

    if not allowed:
        await websocket.close(code=4403, reason="Active clinic message access required.")
        return

    queue = await message_realtime_hub.connect(clinic_id, user_id)
    try:
        await send_message_events(websocket, queue)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        await message_realtime_hub.disconnect(clinic_id, user_id, queue)
