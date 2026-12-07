"""Authenticated WebSocket updates for clinic and staff message threads."""

import asyncio
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.db import SessionLocal
from app.repositories.clinics import ClinicRepository
from app.repositories.memberships import MembershipRepository
from app.repositories.staff_members import StaffMemberRepository
from app.repositories.subscriptions import SubscriptionRepository
from app.repositories.users import UserRepository
from app.services.auth_service import get_supabase_user
from app.services.subscription_access import subscription_grants_access
from app.services.live_access import mfa_satisfied, origin_allowed, socket_access_token, watch_session
from app.services.message_realtime import message_realtime_hub, send_message_events

router = APIRouter(tags=["Message Realtime"])

ACCESS_COOKIE = "careflow_access_token"
STAFF_ROLES = {"clinic_admin", "doctor", "nurse", "receptionist", "billing_staff"}


def _has_message_access(clinic_id: UUID, user_id: UUID, claims: dict) -> bool:
    """Blocking check, used on connect and re-run while the socket is open."""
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
            and mfa_satisfied(profile, claims)
            and clinic and clinic.is_active and membership
        )
        if allowed:
            subscription = SubscriptionRepository(db).get_for_clinic(clinic_id)
            allowed = subscription_grants_access(subscription)
        if allowed and membership.role == "patient":
            return membership.patient_id is not None
        if allowed and membership.role in STAFF_ROLES:
            staff = StaffMemberRepository(db).get_for_user(clinic_id, user_id)
            return bool(staff and staff.is_active and staff.role == membership.role)
        return False


@router.websocket("/auth/clinics/{clinic_id}/messages/live")
async def live_messages(websocket: WebSocket, clinic_id: UUID):
    await websocket.accept()
    if not origin_allowed(websocket):
        await websocket.close(code=4403, reason="Origin is not allowed.")
        return
    token = socket_access_token(websocket, ACCESS_COOKIE)
    if not token:
        await websocket.close(code=4401, reason="Authentication required.")
        return
    try:
        claims = await get_supabase_user(token)
        user_id = UUID(claims["id"])
    except Exception:
        await websocket.close(code=4401, reason="Invalid or expired session.")
        return

    if not await asyncio.to_thread(_has_message_access, clinic_id, user_id, claims):
        await websocket.close(code=4403, reason="Active clinic message access required.")
        return

    queue = await message_realtime_hub.connect(clinic_id, user_id)
    sender = asyncio.create_task(send_message_events(websocket, queue))
    watcher = asyncio.create_task(
        watch_session(websocket, claims, lambda: _has_message_access(clinic_id, user_id, claims))
    )
    try:
        # Whichever ends first (client left, or session/access ended) stops the other.
        await asyncio.wait({sender, watcher}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (sender, watcher):
            task.cancel()
        for task in (sender, watcher):
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass  # disconnect or close errors: the socket is finished either way
        await message_realtime_hub.disconnect(clinic_id, user_id, queue)
