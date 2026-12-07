"""Clinic-admin membership, invitation, and access-removal endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.dependencies.auth import AuthContext, require_clinic_role
from app.models.staff_member import StaffMember
from app.repositories.audit_events import AuditEventRepository
from app.repositories.clinics import ClinicRepository
from app.repositories.memberships import MembershipRepository
from app.repositories.staff_members import StaffMemberRepository
from app.repositories.users import UserRepository
from app.schemas.admin import DeleteUserRequest
from app.schemas.clinic import InvitationRequest
from app.services.account_service import (
    CLINIC_ADMIN_ROLES,
    MEMBER_ROLES,
    membership_data,
    profile_data,
    provision_invited_member,
)


router = APIRouter(prefix="/auth/clinics/{clinic_id}", tags=["Clinic Access"])


@router.get("/members")
def list_members(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("clinic_admin")),
):
    rows = MembershipRepository(context.db).list_clinic_members(clinic_id)
    on_call = {
        user_id: value for user_id, value in context.db.query(StaffMember.auth_user_id, StaffMember.is_on_call)
        .filter(StaffMember.clinic_id == clinic_id).all()
    }
    return [
        {**membership_data(membership), "user": profile_data(user),
         "is_on_call": bool(on_call.get(membership.user_id, False))}
        for membership, user in rows
    ]


class OnCallUpdate(BaseModel):
    is_on_call: bool


@router.put("/members/{user_id}/on-call")
def set_member_on_call(
    clinic_id: UUID,
    user_id: UUID,
    body: OnCallUpdate,
    context: AuthContext = Depends(require_clinic_role("clinic_admin")),
):
    """Doctors on call get emergency patient-message alerts (SRS FR-30)."""
    membership = MembershipRepository(context.db).get_for_user_and_clinic(user_id, clinic_id)
    if membership is None or membership.status != "active":
        raise HTTPException(status_code=404, detail="Active clinic member not found.")
    staff = StaffMemberRepository(context.db).get_for_user(clinic_id, user_id)
    if staff is None or not staff.is_active or staff.role != "doctor":
        raise HTTPException(status_code=422, detail="Only active doctors can be put on call.")
    staff.is_on_call = body.is_on_call
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id,
        action="clinic.member.on_call_changed", resource_type="staff_member", resource_id=str(staff.id),
        details={"is_on_call": body.is_on_call, "role": staff.role},
    )
    context.db.commit()
    return {"user_id": str(user_id), "staff_member_id": str(staff.id), "is_on_call": staff.is_on_call}


@router.get("/membership")
def get_my_membership(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*MEMBER_ROLES, subscription_required=False)),
):
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None or not clinic.is_active:
        raise HTTPException(status_code=404, detail="Clinic not found or inactive.")
    clinic_summary = {
        "id": clinic.id,
        "name": clinic.name,
        # Lets the app hide features the platform owner turned off for this clinic.
        "features": {
            "ai_scribe_enabled": clinic.ai_scribe_enabled,
            "voice_assistant_enabled": clinic.voice_assistant_enabled,
        },
    }
    if context.user.is_super_admin:
        return {"clinic_id": clinic_id, "role": "super_admin", "status": "active", "clinic": clinic_summary}
    membership = next(
        (item for item in context.memberships if item.clinic_id == clinic_id),
        None,
    )
    if membership is None:
        raise HTTPException(status_code=404, detail="Clinic membership not found.")
    return {**membership_data(membership), "clinic": clinic_summary}


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
async def invite_member(
    clinic_id: UUID,
    body: InvitationRequest,
    context: AuthContext = Depends(require_clinic_role("clinic_admin")),
):
    allowed_roles = MEMBER_ROLES if context.user.is_super_admin else CLINIC_ADMIN_ROLES
    return await provision_invited_member(
        db=context.db,
        clinic_id=clinic_id,
        inviter=context.user,
        request=body,
        allowed_roles=allowed_roles,
    )


@router.delete("/members/{user_id}")
def remove_member(
    clinic_id: UUID,
    user_id: UUID,
    body: DeleteUserRequest,
    context: AuthContext = Depends(require_clinic_role("clinic_admin")),
):
    memberships = MembershipRepository(context.db)
    staff_members = StaffMemberRepository(context.db)
    membership = memberships.get_for_user_and_clinic(user_id, clinic_id)
    if membership is None:
        raise HTTPException(status_code=404, detail="Clinic membership not found.")
    if str(body.confirm_email).strip().lower() != membership.user.email.lower():
        raise HTTPException(status_code=422, detail="confirm_email must match the member's email.")
    if membership.user_id == context.user.id:
        raise HTTPException(status_code=409, detail="You cannot remove your own clinic access.")
    if membership.role == "clinic_admin" and not context.user.is_super_admin:
        raise HTTPException(status_code=403, detail="Only a super admin may remove a clinic admin.")
    if membership.user.is_super_admin:
        raise HTTPException(status_code=403, detail="Super admin accounts cannot be removed from a clinic here.")

    staff = staff_members.get_for_user(clinic_id, user_id)
    if staff is not None:
        staff_members.delete(staff)
    memberships.delete(membership)
    context.db.commit()
    return {"clinic_id": str(clinic_id), "user_id": str(user_id), "status": "removed_from_clinic"}


@router.post("/members/{user_id}/restore")
def restore_member_account(
    clinic_id: UUID,
    user_id: UUID,
    body: DeleteUserRequest,
    context: AuthContext = Depends(require_clinic_role("clinic_admin")),
):
    membership = MembershipRepository(context.db).get_for_user_and_clinic(user_id, clinic_id)
    if membership is None:
        raise HTTPException(status_code=404, detail="Clinic membership not found.")
    user = UserRepository(context.db).get(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if user.is_super_admin:
        raise HTTPException(status_code=403, detail="Super admin accounts cannot be restored through clinic access.")
    if str(body.confirm_email).strip().lower() != user.email.lower():
        raise HTTPException(status_code=422, detail="confirm_email must match the user's email.")
    if user.deleted_at is None:
        raise HTTPException(status_code=409, detail="This account is not deleted.")

    user.deleted_at = None
    user.deleted_by_user_id = None
    user.is_active = user.is_active_before_delete if user.is_active_before_delete is not None else True
    user.is_active_before_delete = None
    context.db.commit()
    return profile_data(user)
