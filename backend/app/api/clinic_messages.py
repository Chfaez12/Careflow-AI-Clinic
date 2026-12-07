"""Clinic staff inbox for reviewing and answering patient portal messages."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.dependencies.auth import AuthContext, require_clinic_role
from app.models.message import Message
from app.models.notification import Notification
from app.models.patient import Patient
from app.models.staff_member import StaffMember
from app.models.outbox_event import OutboxEvent
from app.repositories.care_team import MESSAGE_AFTER_APPOINTMENT, CareTeamRepository
from app.repositories.audit_events import AuditEventRepository
from app.repositories.patient_portal import PatientPortalRepository
from app.repositories.patients import PatientRepository
from app.repositories.staff_members import StaffMemberRepository
from app.schemas.patient_portal import (
    InternalMessageCreate,
    InternalMessageRead,
    PortalMessageRead,
    StaffMessageReplyRequest,
    StaffMessageThread,
)
from app.services.notification_service import notify_users, patient_user, staff_user
from app.services.message_realtime import message_realtime_hub


router = APIRouter(prefix="/auth/clinics/{clinic_id}/messages", tags=["Clinic Messages"])
STAFF_MESSAGE_ROLES = ("doctor", "receptionist")
INTERNAL_MESSAGE_ROLES = ("clinic_admin", "doctor", "nurse", "billing_staff", "receptionist")


def _assigned_patient_ids(clinic_id: UUID, context: AuthContext) -> list[UUID] | None:
    if context.user.is_super_admin:
        return None
    membership = next(
        (item for item in context.memberships if item.clinic_id == clinic_id and item.status == "active"),
        None,
    )
    if membership is None or membership.role in {"clinic_admin", "nurse", "receptionist"}:
        return None
    staff = StaffMemberRepository(context.db).get_for_user(clinic_id, context.user.id)
    if staff is None or not staff.is_active or staff.role != membership.role:
        raise HTTPException(status_code=403, detail="An active clinic staff profile is required.")
    care_team = CareTeamRepository(context.db)
    patient_ids = [patient.id for patient in care_team.list_patients_for_staff(clinic_id, staff.id)]
    # Patients whose messages were assigned to this doctor (they wrote to them, or the
    # doctor answered their emergency message) stay reachable for 30 days.
    since = datetime.now(timezone.utc) - MESSAGE_AFTER_APPOINTMENT
    for patient_id in care_team.list_message_patient_ids(clinic_id, staff.id, since=since):
        if patient_id not in patient_ids:
            patient_ids.append(patient_id)
    return patient_ids


@router.get("/inbox", response_model=list[PortalMessageRead])
def get_message_inbox(
    clinic_id: UUID,
    pending_only: bool = Query(default=True),
    context: AuthContext = Depends(require_clinic_role(*STAFF_MESSAGE_ROLES)),
):
    repository = PatientPortalRepository(context.db)
    patient_ids = _assigned_patient_ids(clinic_id, context)
    assigned_staff_id = None
    membership = next(
        (item for item in context.memberships if item.clinic_id == clinic_id and item.status == "active"),
        None,
    )
    if membership is not None and membership.role == "doctor":
        staff = StaffMemberRepository(context.db).get_for_user(clinic_id, context.user.id)
        if staff is None or not staff.is_active or staff.role != "doctor":
            raise HTTPException(status_code=403, detail="An active doctor profile is required.")
        assigned_staff_id = staff.id
    messages = repository.list_clinic_messages_with_patient(
        clinic_id,
        pending_only=pending_only,
        patient_ids=patient_ids,
        assigned_staff_id=assigned_staff_id,
    )
    response_messages = []
    for message, patient in messages:
        repository.add_access_audit(
            clinic_id=clinic_id,
            patient_id=message.patient_id,
            actor_user_id=context.user.id,
            action="patient.message.read_by_staff",
            resource_type="message",
            resource_id=str(message.id),
            details={"source": "clinic_message_inbox", "purpose": "staff_review"},
        )
        response_messages.append(
            PortalMessageRead.model_validate(message).model_copy(
                update={
                    "patient_name": (
                        f"{patient.first_name} {patient.last_name}" if patient else None
                    )
                }
            )
        )
    context.db.commit()
    return response_messages


@router.post("/{message_id}/reply", response_model=PortalMessageRead, status_code=201)
async def reply_to_patient_message(
    clinic_id: UUID,
    message_id: UUID,
    body: StaffMessageReplyRequest,
    context: AuthContext = Depends(require_clinic_role(*STAFF_MESSAGE_ROLES)),
):
    repository = PatientPortalRepository(context.db)
    original = repository.get_clinic_message(clinic_id, message_id)
    if original is None:
        raise HTTPException(status_code=404, detail="Message not found in this clinic.")
    if original.direction != "inbound":
        raise HTTPException(status_code=409, detail="Replies can only be sent to patient messages.")
    if original.channel != "portal":
        raise HTTPException(status_code=409, detail="Only patient-portal messages can receive patient-visible replies.")
    if original.status != "needs_review":
        raise HTTPException(status_code=409, detail="This patient message has already been answered or reviewed.")

    patient_ids = _assigned_patient_ids(clinic_id, context)
    if patient_ids is not None and original.patient_id not in patient_ids:
        raise HTTPException(status_code=403, detail="This patient is not assigned to your care team.")

    staff_member = StaffMemberRepository(context.db).get_for_user(clinic_id, context.user.id)
    if staff_member is None or not staff_member.is_active:
        raise HTTPException(status_code=403, detail="An active clinic staff profile is required to reply.")
    membership = next(
        (item for item in context.memberships if item.clinic_id == clinic_id and item.status == "active"),
        None,
    )
    if membership is None or (
        membership.role != "clinic_admin"
        and (membership.role not in {"doctor", "receptionist"} or staff_member.id != original.assigned_staff_id)
    ):
        raise HTTPException(
            status_code=403,
            detail="Only the staff member assigned to this message or a clinic admin can send a patient-visible reply.",
        )
    return await _send_patient_reply(context, repository, clinic_id, original, staff_member, body.body,
                                     source="clinic_message_inbox")


async def _send_patient_reply(context: AuthContext, repository: PatientPortalRepository, clinic_id: UUID,
                              original: Message, staff_member: StaffMember, text: str, *, source: str) -> Message:
    """Save a patient-visible reply, mark the original answered and tell the patient."""
    now = datetime.now(timezone.utc)
    reply = Message(
        clinic_id=clinic_id,
        patient_id=original.patient_id,
        channel="portal",
        direction="outbound",
        body=text.strip(),
        status="portal_delivered",
        triage_level=original.triage_level,
        assigned_staff_id=staff_member.id,
        sender_staff_id=staff_member.id,
        reply_to_message_id=original.id,
    )
    original.status = "answered"
    original.reviewed_at = now
    original.reviewed_by_staff_id = staff_member.id
    original.assigned_staff_id = staff_member.id
    repository.add(reply)
    context.db.flush()
    repository.add_access_audit(
        clinic_id=clinic_id,
        patient_id=original.patient_id,
        actor_user_id=context.user.id,
        action="patient.message.replied_by_staff",
        resource_type="message",
        resource_id=str(reply.id),
        details={"source": source, "purpose": "staff_reply"},
    )
    patient_user_id = patient_user(context.db, clinic_id, original.patient_id)
    patient = PatientRepository(context.db).get_in_clinic(clinic_id, original.patient_id)
    if patient_user_id:
        notify_users(
            context.db, clinic_id=clinic_id, recipient_user_ids=[patient_user_id],
            actor_user_id=context.user.id, event_type="patient.message.replied",
            title="Your clinic replied", body="Your care team sent you a secure message.",
            resource_type="message", resource_id=reply.id, target_page="Messages",
        )
    context.db.commit()
    context.db.refresh(reply)
    await message_realtime_hub.publish(
        clinic_id,
        [patient_user_id] if patient_user_id else [],
        {
            "type": "message.created",
            "channel": "patient",
            "message": {
                "id": str(reply.id),
                "patient_id": str(original.patient_id),
                "patient_name": f"{patient.first_name} {patient.last_name}" if patient else None,
                "sender_name": staff_member.full_name,
                "direction": reply.direction,
                "channel": reply.channel,
                "body": reply.body,
                "status": reply.status,
                "triage_level": reply.triage_level,
                "assigned_staff_id": str(staff_member.id),
                "sender_staff_id": str(staff_member.id),
                "reply_to_message_id": str(original.id),
                "created_at": reply.created_at.isoformat(),
            },
        },
    )
    return reply


@router.get("/patients/{patient_id}/conversation", response_model=list[PortalMessageRead])
def get_patient_message_conversation(
    clinic_id: UUID,
    patient_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*STAFF_MESSAGE_ROLES)),
):
    patient = PatientRepository(context.db).get_in_clinic(clinic_id, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found in this clinic.")

    patient_ids = _assigned_patient_ids(clinic_id, context)
    if patient_ids is not None and patient_id not in patient_ids:
        raise HTTPException(status_code=403, detail="This patient is not assigned to your care team.")

    assigned_staff_id = None
    membership = next(
        (item for item in context.memberships if item.clinic_id == clinic_id and item.status == "active"),
        None,
    )
    if membership is not None and membership.role == "doctor":
        staff = StaffMemberRepository(context.db).get_for_user(clinic_id, context.user.id)
        if staff is None or not staff.is_active or staff.role != "doctor":
            raise HTTPException(status_code=403, detail="An active doctor profile is required.")
        assigned_staff_id = staff.id

    repository = PatientPortalRepository(context.db)
    messages = repository.list_patient_conversation_with_sender(
        clinic_id, patient_id, assigned_staff_id=assigned_staff_id,
    )
    result = [
        PortalMessageRead.model_validate(message).model_copy(
            update={
                "patient_name": f"{patient.first_name} {patient.last_name}",
                "sender_name": (
                    sender.full_name if sender else f"{patient.first_name} {patient.last_name}"
                ),
            }
        )
        for message, sender in messages
    ]
    for message, _sender in messages:
        repository.add_access_audit(
            clinic_id=clinic_id,
            patient_id=patient_id,
            actor_user_id=context.user.id,
            action="patient.message.conversation.read_by_staff",
            resource_type="message",
            resource_id=str(message.id),
            details={"source": "clinic_message_inbox"},
        )
    context.db.commit()
    return result


@router.get("/{message_id}/thread", response_model=StaffMessageThread)
def get_staff_message_thread(
    clinic_id: UUID,
    message_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*STAFF_MESSAGE_ROLES)),
):
    repository = PatientPortalRepository(context.db)
    original = repository.get_clinic_message(clinic_id, message_id)
    if original is None or original.channel != "portal" or original.direction != "inbound":
        raise HTTPException(status_code=404, detail="Patient message not found in this clinic.")
    membership = next(
        (item for item in context.memberships if item.clinic_id == clinic_id and item.status == "active"),
        None,
    )
    staff_member = StaffMemberRepository(context.db).get_for_user(clinic_id, context.user.id)
    if membership is None or staff_member is None or not staff_member.is_active:
        raise HTTPException(status_code=403, detail="An active clinic staff profile is required.")
    if membership.role == "doctor" and staff_member.id != original.assigned_staff_id:
        raise HTTPException(status_code=403, detail="This message is assigned to another doctor.")

    internal_messages = repository.list_internal_messages(clinic_id, original.id)
    repository.add_access_audit(
        clinic_id=clinic_id,
        patient_id=original.patient_id,
        actor_user_id=context.user.id,
        action="patient.message.staff_thread.read",
        resource_type="message_thread",
        resource_id=str(original.id),
        details={"source": "clinic_message_inbox", "purpose": "staff_coordination"},
    )
    context.db.commit()
    return {"patient_message": original, "internal_messages": internal_messages}


@router.get("/internal/{staff_member_id}", response_model=list[InternalMessageRead])
def get_internal_conversation(
    clinic_id: UUID,
    staff_member_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*INTERNAL_MESSAGE_ROLES)),
):
    repository = PatientPortalRepository(context.db)
    staff_repository = StaffMemberRepository(context.db)
    membership = next(
        (item for item in context.memberships if item.clinic_id == clinic_id and item.status == "active"),
        None,
    )
    sender = staff_repository.get_for_user(clinic_id, context.user.id)
    recipient = staff_repository.get_for_clinic(clinic_id, staff_member_id)
    if membership is None or sender is None or not sender.is_active or sender.role != membership.role:
        raise HTTPException(status_code=403, detail="An active clinic staff profile is required.")
    if recipient is None or not recipient.is_active:
        raise HTTPException(status_code=404, detail="Active recipient staff member not found in this clinic.")
    messages = repository.list_staff_conversation(clinic_id, sender.id, recipient.id)
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, action="staff.message.conversation.read",
        resource_type="staff_conversation", resource_id=f"{sender.id}:{recipient.id}",
        details={"source": "clinic_messages", "recipient_staff_id": str(recipient.id)},
    )
    context.db.commit()
    return [
        InternalMessageRead.model_validate(message).model_copy(
            update={"sender_name": sender.full_name if message.sender_staff_id == sender.id else recipient.full_name}
        )
        for message in messages
    ]


@router.get("/internal-recipients")
def list_internal_recipients(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*INTERNAL_MESSAGE_ROLES)),
):
    sender = StaffMemberRepository(context.db).get_for_user(clinic_id, context.user.id)
    if sender is None or not sender.is_active:
        raise HTTPException(status_code=403, detail="An active clinic staff profile is required.")
    return [
        {"staff_member_id": member.id, "full_name": member.full_name, "role": member.role}
        for member in StaffMemberRepository(context.db).list_internal_recipients(clinic_id)
        if member.id != sender.id
    ]


@router.post("/internal", response_model=InternalMessageRead, status_code=201)
async def send_internal_message(
    clinic_id: UUID,
    body: InternalMessageCreate,
    context: AuthContext = Depends(require_clinic_role(*INTERNAL_MESSAGE_ROLES)),
):
    repository = PatientPortalRepository(context.db)
    membership = next(
        (item for item in context.memberships if item.clinic_id == clinic_id and item.status == "active"),
        None,
    )
    staff_repository = StaffMemberRepository(context.db)
    sender = staff_repository.get_for_user(clinic_id, context.user.id)
    recipient = staff_repository.get_for_clinic(clinic_id, body.recipient_staff_member_id)
    if membership is None or sender is None or not sender.is_active or sender.role != membership.role:
        raise HTTPException(status_code=403, detail="An active clinic staff profile is required.")
    if recipient is None or not recipient.is_active:
        raise HTTPException(status_code=404, detail="Active recipient staff member not found in this clinic.")
    if recipient.id == sender.id:
        raise HTTPException(status_code=422, detail="You cannot send an internal message to yourself.")

    internal = Message(
        clinic_id=clinic_id,
        patient_id=None,
        channel="staff_internal",
        direction="internal",
        body=body.body.strip(),
        status="internal",
        sender_staff_id=sender.id,
        recipient_staff_id=recipient.id,
    )
    repository.add(internal)
    context.db.flush()
    context.db.add(OutboxEvent(
        clinic_id=clinic_id,
        event_type="staff.message.direct",
        aggregate_type="message",
        aggregate_id=f"{sender.id}:{recipient.id}",
        payload={
            "internal_message_id": str(internal.id),
            "sender_staff_id": str(sender.id),
            "recipient_staff_id": str(recipient.id),
        },
    ))
    recipient_user_id = staff_user(context.db, clinic_id, recipient.id)
    if recipient_user_id:
        notify_users(
            context.db, clinic_id=clinic_id, recipient_user_ids=[recipient_user_id],
            actor_user_id=context.user.id, event_type="staff.message.direct",
            title="New staff message", body="You have a new internal clinic message.",
            resource_type="staff_message", resource_id=internal.id, target_page="Messages",
        )
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id,
        actor_user_id=context.user.id,
        action="staff.message.direct.sent",
        resource_type="staff_conversation",
        resource_id=f"{sender.id}:{recipient.id}",
        details={"source": "clinic_message_inbox", "sender_staff_id": str(sender.id), "recipient_staff_id": str(recipient.id)},
    )
    context.db.commit()
    context.db.refresh(internal)
    await message_realtime_hub.publish(
        clinic_id,
        [recipient_user_id] if recipient_user_id else [],
        {
            "type": "message.created",
            "channel": "staff",
            "message": {
                "id": str(internal.id),
                "body": internal.body,
                "sender_staff_id": str(sender.id),
                "recipient_staff_id": str(recipient.id),
                "sender_name": sender.full_name,
                "created_at": internal.created_at.isoformat(),
            },
        },
    )
    return internal


# ---------------------------------------------------------------- emergency alerts (SRS FR-30)
#
# An emergency message is assigned to the person the patient wrote to, but the
# alert goes to on-call staff too. These endpoints let everyone who was alerted
# read that one message and say they are handling it, without opening the
# assignee's inbox to them.

EMERGENCY_ROLES = ("clinic_admin", "doctor", "nurse", "receptionist")
EMERGENCY_EVENT = "patient.message.emergency"


def _emergency_message(clinic_id: UUID, message_id: UUID, context: AuthContext) -> tuple[Message, StaffMember | None]:
    message = context.db.query(Message).filter_by(clinic_id=clinic_id, id=message_id).first()
    if message is None or message.triage_level != "emergency" or message.patient_id is None:
        raise HTTPException(status_code=404, detail="Emergency message not found.")
    staff = StaffMemberRepository(context.db).get_for_user(clinic_id, context.user.id)
    alerted = context.db.query(Notification.id).filter(
        Notification.clinic_id == clinic_id,
        Notification.recipient_user_id == context.user.id,
        Notification.event_type == EMERGENCY_EVENT,
        Notification.resource_id == str(message.id),
    ).first() is not None
    assignee = staff is not None and message.assigned_staff_id == staff.id
    if not (alerted or assignee or context.user.is_super_admin):
        raise HTTPException(status_code=403, detail="Only staff alerted about this emergency can open it.")
    return message, staff


def _staff_name(context: AuthContext, staff_id: UUID | None) -> dict | None:
    if staff_id is None:
        return None
    staff = context.db.get(StaffMember, staff_id)
    return {"id": staff.id, "full_name": staff.full_name, "role": staff.role} if staff else None


def _emergency_data(context: AuthContext, message: Message, staff: StaffMember | None) -> dict:
    patient = context.db.get(Patient, message.patient_id)
    replies = (
        context.db.query(Message, StaffMember.full_name)
        .outerjoin(StaffMember, StaffMember.id == Message.sender_staff_id)
        .filter(Message.clinic_id == message.clinic_id, Message.reply_to_message_id == message.id)
        .order_by(Message.created_at.asc())
        .all()
    )
    membership_role = next((item.role for item in context.memberships
                            if item.clinic_id == message.clinic_id and item.status == "active"), None)
    return {
        "id": message.id,
        "replies": [{"id": reply.id, "body": reply.body, "created_at": reply.created_at, "sender_name": name}
                    for reply, name in replies],
        "can_reply": message.status == "needs_review" and message.channel == "portal" and (
            membership_role in {"doctor", "clinic_admin"}
            or bool(staff and message.assigned_staff_id == staff.id and membership_role == "receptionist")
        ) and staff is not None and staff.is_active,
        "body": message.body,
        "created_at": message.created_at,
        "status": message.status,
        "assigned_to": _staff_name(context, message.assigned_staff_id),
        "is_assigned_to_me": bool(staff and message.assigned_staff_id == staff.id),
        "handled_at": message.reviewed_at,
        "handled_by": _staff_name(context, message.reviewed_by_staff_id),
        "patient": {
            "id": patient.id,
            "name": f"{patient.first_name} {patient.last_name}",
            "date_of_birth": patient.date_of_birth,
            "phone": patient.phone,
            "emergency_contact_name": patient.emergency_contact_name,
            "emergency_contact_phone": patient.emergency_contact_phone,
        } if patient else None,
    }


@router.get("/emergency/{message_id}")
def get_emergency_message(
    clinic_id: UUID,
    message_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*EMERGENCY_ROLES)),
):
    message, staff = _emergency_message(clinic_id, message_id, context)
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, patient_id=message.patient_id,
        action="patient.message.emergency_viewed", resource_type="message", resource_id=str(message.id),
        details={"source": "emergency_alert"},
    )
    context.db.commit()
    return _emergency_data(context, message, staff)


@router.post("/emergency/{message_id}/acknowledge")
async def acknowledge_emergency_message(
    clinic_id: UUID,
    message_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*EMERGENCY_ROLES)),
):
    """Say "I'm handling it": the other alerted staff are told, so work isn't duplicated."""
    message, staff = _emergency_message(clinic_id, message_id, context)
    now = datetime.now(timezone.utc)
    first = message.reviewed_at is None
    if first:
        message.reviewed_at = now
        message.reviewed_by_staff_id = staff.id if staff else None
    context.db.query(Notification).filter(
        Notification.recipient_user_id == context.user.id,
        Notification.resource_id == str(message.id),
        Notification.read_at.is_(None),
    ).update({Notification.read_at: now}, synchronize_session=False)
    handler = staff.full_name if staff else (context.user.full_name or "A staff member")
    others = []
    if first:
        others = [row[0] for row in context.db.query(Notification.recipient_user_id).filter(
            Notification.clinic_id == clinic_id,
            Notification.event_type == EMERGENCY_EVENT,
            Notification.resource_id == str(message.id),
            Notification.recipient_user_id != context.user.id,
        ).distinct().all()]
        patient = context.db.get(Patient, message.patient_id)
        notify_users(
            context.db, clinic_id=clinic_id, recipient_user_ids=others, actor_user_id=context.user.id,
            event_type="patient.message.emergency_acknowledged",
            title=f"{handler} is handling the emergency",
            body=f"{handler} is handling the emergency message from {patient.first_name} {patient.last_name}." if patient
            else f"{handler} is handling an emergency patient message.",
            resource_type="message", resource_id=message.id, target_page="Messages",
        )
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, patient_id=message.patient_id,
        action="patient.message.emergency_acknowledged", resource_type="message", resource_id=str(message.id),
        details={"first_responder": first},
    )
    context.db.commit()
    if others:
        await message_realtime_hub.publish(clinic_id, others, {
            "type": "emergency.acknowledged", "message_id": str(message.id), "handled_by": handler,
        })
    return _emergency_data(context, message, staff)


class EmergencyReply(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


@router.post("/emergency/{message_id}/reply", response_model=PortalMessageRead, status_code=201)
async def reply_to_emergency_message(
    clinic_id: UUID,
    message_id: UUID,
    body: EmergencyReply,
    context: AuthContext = Depends(require_clinic_role(*EMERGENCY_ROLES)),
):
    """An alerted doctor replies to the patient directly, even if the patient wrote
    to someone else and is not on the doctor's care team. The doctor becomes the
    message's owner, so the conversation continues in their Messages page."""
    message, staff = _emergency_message(clinic_id, message_id, context)
    role = next((item.role for item in context.memberships if item.clinic_id == clinic_id and item.status == "active"), None)
    if staff is None or not staff.is_active:
        raise HTTPException(status_code=403, detail="An active clinic staff profile is required to reply.")
    if not (role in {"doctor", "clinic_admin"} or (role == "receptionist" and message.assigned_staff_id == staff.id)):
        raise HTTPException(status_code=403, detail="Only a doctor, a clinic admin or the person the patient wrote to can reply.")
    if message.channel != "portal" or message.direction != "inbound":
        raise HTTPException(status_code=409, detail="Only patient-portal messages can receive a patient-visible reply.")
    if message.status != "needs_review":
        raise HTTPException(status_code=409, detail="Someone has already replied to this message.")
    repository = PatientPortalRepository(context.db)
    first_responder = message.reviewed_at is None
    others = [row[0] for row in context.db.query(Notification.recipient_user_id).filter(
        Notification.clinic_id == clinic_id,
        Notification.event_type == EMERGENCY_EVENT,
        Notification.resource_id == str(message.id),
        Notification.recipient_user_id != context.user.id,
    ).distinct().all()]
    context.db.query(Notification).filter(
        Notification.recipient_user_id == context.user.id,
        Notification.resource_id == str(message.id),
        Notification.read_at.is_(None),
    ).update({Notification.read_at: datetime.now(timezone.utc)}, synchronize_session=False)
    if others:
        notify_users(
            context.db, clinic_id=clinic_id, recipient_user_ids=others, actor_user_id=context.user.id,
            event_type="patient.message.emergency_acknowledged",
            title=f"{staff.full_name} replied to the emergency",
            body=f"{staff.full_name} replied to the patient's emergency message.",
            resource_type="message", resource_id=message.id, target_page="Messages",
        )
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, patient_id=message.patient_id,
        action="patient.message.emergency_replied", resource_type="message", resource_id=str(message.id),
        details={"first_responder": first_responder, "previous_assignee": str(message.assigned_staff_id)
                 if message.assigned_staff_id else None},
    )
    reply = await _send_patient_reply(context, repository, clinic_id, message, staff, body.body,
                                      source="emergency_alert")
    if others:
        await message_realtime_hub.publish(clinic_id, others, {
            "type": "emergency.acknowledged", "message_id": str(message.id), "handled_by": staff.full_name,
        })
    return reply

