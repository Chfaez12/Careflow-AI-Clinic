"""Self-service patient portal endpoints."""

import json
import logging
import re
from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError

from app.dependencies.auth import AuthContext, require_clinic_role
from app.core.config import settings
from app.models.appointment import Appointment
from app.models.message import Message
from app.models.outbox_event import OutboxEvent
from app.repositories.appointments import AppointmentRepository
from app.repositories.care_team import CareTeamRepository
from app.repositories.clinic_setup import ClinicSetupRepository
from app.repositories.clinics import ClinicRepository
from app.repositories.patient_portal import PatientPortalRepository
from app.repositories.patients import PatientRepository
from app.repositories.staff_members import StaffMemberRepository
from app.schemas.patient_portal import (
    AppointmentBookingRequest,
    AppointmentCancelRequest,
    AppointmentRescheduleRequest,
    PortalDoctorRead,
    PortalMessageRecipientRead,
    PortalAppointmentRead,
    PortalMessageCreate,
    PortalMessageRead,
)
from app.schemas.portal_voice_assistant import PortalAssistantRequest, PortalAssistantResponse
from app.services.scheduling_service import booking_fingerprint, validate_booking
from app.services.notification_service import notify_appointment_change, notify_users, on_call_recipients, staff_user
from app.services.message_realtime import message_realtime_hub
from app.services.portal_voice_assistant import respond_to_patient
from app.services.note_text import strip_ai_review_text


router = APIRouter(prefix="/auth/clinics/{clinic_id}/portal", tags=["Patient Portal"])
PATIENT_MUTABLE_APPOINTMENT_STATUSES = {"scheduled", "booked", "confirmed", "requested"}
logger = logging.getLogger(__name__)


@router.post("/voice/session", status_code=status.HTTP_201_CREATED)
async def create_patient_voice_session(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    """Create a short-lived room token and privately dispatch the signed-in patient context."""
    patient = _get_linked_patient(clinic_id, context)
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    if not clinic.voice_assistant_enabled:
        raise HTTPException(status_code=403, detail="The voice assistant is not available for this clinic.")
    if not all((settings.livekit_url, settings.livekit_api_key, settings.livekit_api_secret)):
        raise HTTPException(status_code=503, detail="The voice assistant is not configured yet.")

    try:
        from livekit import api

        room_name = f"careflow-patient-{uuid4()}"
        identity = f"patient-{uuid4()}"
        token = (
            api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret.get_secret_value())
            .with_identity(identity)
            .with_name("CareFlow patient")
            .with_ttl(timedelta(minutes=15))
            .with_grants(api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
                # Text chat uses LiveKit text streams, which require data publishing.
                can_publish_data=True,
                can_publish_sources=["microphone"],
            ))
            .to_jwt()
        )
        metadata = json.dumps({
            "clinic_id": str(clinic_id),
            "clinic_timezone": clinic.timezone or "UTC",
            "careflow_access_token": context.access_token,
        })
        async with api.LiveKitAPI(
            settings.livekit_url,
            settings.livekit_api_key,
            settings.livekit_api_secret.get_secret_value(),
        ) as livekit:
            dispatch = api.CreateAgentDispatchRequest(
                agent_name="careflow-patient-portal",
                room=room_name,
                metadata=metadata,
                **({"deployment": settings.livekit_agent_deployment} if settings.livekit_agent_deployment else {}),
            )
            await livekit.agent_dispatch.create_dispatch(dispatch)
    except Exception as exc:
        logger.warning("Could not create patient voice session (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not start the voice assistant. Please try again.") from exc

    # Counted in the platform owner's per-clinic usage report.
    _audit_portal_action(
        PatientPortalRepository(context.db), clinic_id=clinic_id, patient_id=patient.id, context=context,
        action="patient.portal.voice_session.started", resource_type="patient_voice_assistant",
    )
    context.db.commit()
    return {"server_url": settings.livekit_url, "participant_token": token}


_WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@router.get("/clinic-info")
def get_portal_clinic_info(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    """Clinic details a patient may see: name, phone, address and opening hours.

    The clinic's account email is left out on purpose: it is the clinic admin's
    sign-in address, not a public contact.
    """
    _get_linked_patient(clinic_id, context)
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None or not clinic.is_active:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    hours = ClinicSetupRepository(context.db).list_business_hours(clinic_id)
    return {
        "name": clinic.name,
        "phone": clinic.phone,
        "address": clinic.address,
        "timezone": clinic.timezone,
        "business_hours": [
            {
                "weekday": item.weekday,
                "day": _WEEKDAY_NAMES[item.weekday] if 0 <= item.weekday <= 6 else str(item.weekday),
                "is_closed": bool(item.is_closed or item.opens_at is None or item.closes_at is None),
                "opens_at": item.opens_at.strftime("%H:%M") if item.opens_at and not item.is_closed else None,
                "closes_at": item.closes_at.strftime("%H:%M") if item.closes_at and not item.is_closed else None,
            }
            for item in hours
        ],
    }


def _get_linked_patient(clinic_id: UUID, context: AuthContext):
    membership = next(
        (
            item for item in context.memberships
            if item.clinic_id == clinic_id and item.role == "patient" and item.status == "active"
        ),
        None,
    )
    if membership is None or membership.patient_id is None:
        raise HTTPException(status_code=403, detail="This patient account is not linked to a patient record.")
    patient = PatientRepository(context.db).get_in_clinic(clinic_id, membership.patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient record not found.")
    return patient


def _audit_portal_action(
    repository: PatientPortalRepository,
    *,
    clinic_id: UUID,
    patient_id: UUID,
    context: AuthContext,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
) -> None:
    repository.add_access_audit(
        clinic_id=clinic_id,
        patient_id=patient_id,
        actor_user_id=context.user.id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
    )


def _triage_message(body: str) -> str:
    text = re.sub(r"\s+", " ", body.casefold())
    emergency_terms = (
        "chest pain", "can't breathe", "cannot breathe", "difficulty breathing",
        "unconscious", "not breathing", "severe bleeding", "overdose", "suicid",
        "stroke", "seizure", "anaphylaxis",
    )
    if any(term in text for term in emergency_terms):
        return "emergency"
    urgent_terms = (
        "side effect", "dizzy", "dizziness", "dazy", "dazed", "drowsy", "sleepy",
        "lightheaded", "reaction", "worsening", "severe pain", "high fever",
        "medicine makes", "medication makes",
    )
    if any(term in text for term in urgent_terms):
        return "urgent"
    administrative_terms = ("billing", "insurance", "receipt", "clinic hours", "address")
    if any(term in text for term in administrative_terms):
        return "administrative"
    return "routine"


@router.get("/me")
def get_my_patient_portal(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    repository = PatientPortalRepository(context.db)
    records = repository.get_records(clinic_id, patient.id)
    _audit_portal_action(
        repository,
        clinic_id=clinic_id,
        patient_id=patient.id,
        context=context,
        action="patient.portal.read",
        resource_type="patient_portal",
    )
    context.db.commit()

    return {
        "patient": {
            "id": patient.id,
            "first_name": patient.first_name,
            "last_name": patient.last_name,
            "date_of_birth": patient.date_of_birth,
            "sex": patient.sex,
            "phone": patient.phone,
            "email": patient.email,
            "address": patient.address,
            "emergency_contact_name": patient.emergency_contact_name,
            "emergency_contact_phone": patient.emergency_contact_phone,
        },
        "appointments": [
            {
                "id": item.id,
                "starts_at": item.starts_at,
                "ends_at": item.ends_at,
                "status": item.status,
                "reason": item.reason,
            }
            for item in records.appointments
        ],
        "allergies": [
            {
                "id": item.id,
                "substance": item.substance,
                "reaction": item.reaction,
                "severity": item.severity,
                "status": item.status,
            }
            for item in records.allergies
        ],
        "medications": [
            {
                "id": item.id,
                "name": item.name,
                "dose": item.dose,
                "route": item.route,
                "frequency": item.frequency,
                "status": item.status,
                "start_date": item.start_date,
                "end_date": item.end_date,
            }
            for item in records.medications
        ],
        "signed_notes": [
            {
                "id": item.id,
                "visit_id": item.visit_id,
                # Notes signed before the accept step stripped it may still carry the
                # AI review banner and "(not stated)" reminders; patients never see them.
                "content": strip_ai_review_text(item.content),
                "signed_at": item.signed_at,
            }
            for item in records.signed_notes
        ],
        "signed_orders": [
            {
                "id": item.id,
                "visit_id": item.visit_id,
                "order_type": item.order_type,
                "status": item.status,
                "details": item.details,
                "notes": item.notes,
                "signed_at": item.signed_at,
                "created_at": item.created_at,
            }
            for item in records.signed_orders
        ],
    }


@router.post("/assistant/respond", response_model=PortalAssistantResponse)
def respond_to_portal_assistant(
    clinic_id: UUID,
    body: PortalAssistantRequest,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    repository = PatientPortalRepository(context.db)
    clinic = ClinicRepository(context.db).get(clinic_id)
    response = respond_to_patient(
        body.message,
        repository.list_appointments(clinic_id, patient.id),
        clinic.timezone if clinic else "UTC",
    )
    _audit_portal_action(
        repository,
        clinic_id=clinic_id,
        patient_id=patient.id,
        context=context,
        action="patient.portal.voice_assistant.used",
        resource_type="patient_voice_assistant",
    )
    context.db.commit()
    return response


@router.get("/appointments", response_model=list[PortalAppointmentRead])
def list_my_appointments(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    repository = PatientPortalRepository(context.db)
    appointments = repository.list_appointments(clinic_id, patient.id)
    _audit_portal_action(
        repository, clinic_id=clinic_id, patient_id=patient.id, context=context,
        action="patient.portal.appointments.read", resource_type="appointment_collection",
    )
    context.db.commit()
    return appointments


@router.post("/appointments", response_model=PortalAppointmentRead, status_code=status.HTTP_201_CREATED)
def book_appointment(
    clinic_id: UUID,
    body: AppointmentBookingRequest,
    response: Response,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=100),
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    appointments = AppointmentRepository(context.db)
    if appointments.lock_patient(clinic_id, patient.id) is None:
        raise HTTPException(status_code=404, detail="Patient record not found.")
    fingerprint = booking_fingerprint(
        patient_id=patient.id, starts_at=body.starts_at, ends_at=body.ends_at,
        assigned_staff_id=body.assigned_staff_id, room_id=None, reason=body.reason,
    )
    existing = appointments.get_by_idempotency_key(clinic_id, idempotency_key)
    if existing is not None:
        if existing.request_fingerprint != fingerprint:
            raise HTTPException(status_code=409, detail="This Idempotency-Key was already used for a different appointment request.")
        response.status_code = status.HTTP_200_OK
        return existing

    setup = ClinicSetupRepository(context.db)
    doctor = next((item for item in setup.list_active_doctors(clinic_id) if item.id == body.assigned_staff_id), None)
    if doctor is None:
        raise HTTPException(status_code=404, detail="Active doctor not found in this clinic.")
    if appointments.lock_staff(clinic_id, doctor.id) is None:
        raise HTTPException(status_code=409, detail="The selected doctor is no longer active.")
    clinic = ClinicRepository(context.db).get(clinic_id)
    validate_booking(setup, clinic, starts_at=body.starts_at, ends_at=body.ends_at,
                    staff_member_id=doctor.id, patient_id=patient.id)

    appointment = Appointment(
        clinic_id=clinic_id,
        patient_id=patient.id,
        assigned_staff_id=doctor.id,
        room_id=None,
        idempotency_key=idempotency_key,
        request_fingerprint=fingerprint,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        reason=body.reason,
        status="scheduled",
        source="patient_portal",
    )
    appointments.add(appointment)
    portal_repository = PatientPortalRepository(context.db)
    portal_repository.add(OutboxEvent(
        clinic_id=clinic_id,
        event_type="appointment.booked",
        aggregate_type="appointment",
        aggregate_id=str(appointment.id),
        payload={"appointment_id": str(appointment.id), "patient_id": str(patient.id),
                 "assigned_staff_id": str(doctor.id), "room_id": None},
    ))
    notify_appointment_change(
        context.db, appointment=appointment,
        patient_name=f"{patient.first_name} {patient.last_name}",
        actor_user_id=context.user.id, event_type="appointment.booked",
        title="New appointment booked", verb="was booked",
    )
    _audit_portal_action(
        portal_repository, clinic_id=clinic_id, patient_id=patient.id, context=context,
        action="patient.portal.appointment.booked", resource_type="appointment",
        resource_id=str(appointment.id),
    )
    try:
        context.db.flush()
        context.db.commit()
    except IntegrityError as exc:
        context.db.rollback()
        duplicate = appointments.get_by_idempotency_key(clinic_id, idempotency_key)
        if duplicate is not None and duplicate.request_fingerprint == fingerprint:
            response.status_code = status.HTTP_200_OK
            return duplicate
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="This Idempotency-Key was already used for a different appointment request.") from exc
        raise HTTPException(status_code=409, detail="Appointment could not be booked because a scheduling constraint changed.") from exc
    context.db.refresh(appointment)
    return appointment


@router.patch("/appointments/{appointment_id}/reschedule", response_model=PortalAppointmentRead)
def reschedule_appointment(
    clinic_id: UUID,
    appointment_id: UUID,
    body: AppointmentRescheduleRequest,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    appointments = AppointmentRepository(context.db)
    if appointments.lock_patient(clinic_id, patient.id) is None:
        raise HTTPException(status_code=404, detail="Patient record not found.")
    repository = PatientPortalRepository(context.db)
    appointment = repository.get_appointment(clinic_id, patient.id, appointment_id)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    if appointment.status.casefold() not in PATIENT_MUTABLE_APPOINTMENT_STATUSES:
        raise HTTPException(status_code=409, detail="This appointment cannot be rescheduled.")
    previous_assigned_staff_id = appointment.assigned_staff_id
    setup = ClinicSetupRepository(context.db)
    doctor = next((item for item in setup.list_active_doctors(clinic_id) if item.id == body.assigned_staff_id), None)
    if doctor is None:
        raise HTTPException(status_code=404, detail="Active doctor not found in this clinic.")
    if appointments.lock_staff(clinic_id, doctor.id) is None:
        raise HTTPException(status_code=409, detail="The selected doctor is no longer active.")
    clinic = ClinicRepository(context.db).get(clinic_id)
    validate_booking(setup, clinic, starts_at=body.starts_at, ends_at=body.ends_at,
                    staff_member_id=doctor.id, patient_id=patient.id,
                    exclude_appointment_id=appointment.id)

    appointment.starts_at = body.starts_at
    appointment.ends_at = body.ends_at
    appointment.assigned_staff_id = doctor.id
    # A new time may clash with the old room, so reception assigns one again at check-in.
    appointment.room_id = None
    if body.reason is not None:
        appointment.reason = body.reason
    notify_appointment_change(
        context.db, appointment=appointment,
        patient_name=f"{patient.first_name} {patient.last_name}",
        actor_user_id=context.user.id, event_type="appointment.rescheduled",
        title="Appointment rescheduled", verb="was rescheduled",
        additional_staff_member_ids=(previous_assigned_staff_id,) if previous_assigned_staff_id else (),
    )
    _audit_portal_action(
        repository, clinic_id=clinic_id, patient_id=patient.id, context=context,
        action="patient.portal.appointment.rescheduled", resource_type="appointment",
        resource_id=str(appointment.id),
    )
    repository.add(OutboxEvent(
        clinic_id=clinic_id,
        event_type="appointment.rescheduled",
        aggregate_type="appointment",
        aggregate_id=str(appointment.id),
        payload={"appointment_id": str(appointment.id), "patient_id": str(patient.id),
                 "assigned_staff_id": str(doctor.id), "room_id": None},
    ))
    context.db.commit()
    context.db.refresh(appointment)
    return appointment


@router.post("/appointments/{appointment_id}/cancel", response_model=PortalAppointmentRead)
def cancel_appointment(
    clinic_id: UUID,
    appointment_id: UUID,
    body: AppointmentCancelRequest,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    repository = PatientPortalRepository(context.db)
    appointment = repository.get_appointment(clinic_id, patient.id, appointment_id)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    if appointment.status.casefold() not in PATIENT_MUTABLE_APPOINTMENT_STATUSES:
        raise HTTPException(status_code=409, detail="This appointment cannot be cancelled.")
    appointment.status = "cancelled"
    appointment.cancellation_reason = body.reason
    notify_appointment_change(
        context.db, appointment=appointment,
        patient_name=f"{patient.first_name} {patient.last_name}",
        actor_user_id=context.user.id, event_type="appointment.cancelled",
        title="Appointment cancelled", verb="was cancelled",
    )
    _audit_portal_action(
        repository, clinic_id=clinic_id, patient_id=patient.id, context=context,
        action="patient.portal.appointment.cancelled", resource_type="appointment",
        resource_id=str(appointment.id),
    )
    repository.add(OutboxEvent(
        clinic_id=clinic_id,
        event_type="appointment.cancelled",
        aggregate_type="appointment",
        aggregate_id=str(appointment.id),
        payload={"appointment_id": str(appointment.id), "patient_id": str(patient.id)},
    ))
    context.db.commit()
    context.db.refresh(appointment)
    return appointment


@router.get("/messages", response_model=list[PortalMessageRead])
def list_my_messages(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    repository = PatientPortalRepository(context.db)
    messages = repository.list_messages_with_sender(clinic_id, patient.id)
    _audit_portal_action(
        repository, clinic_id=clinic_id, patient_id=patient.id, context=context,
        action="patient.portal.messages.read", resource_type="message_collection",
    )
    context.db.commit()
    return [
        PortalMessageRead.model_validate(message).model_copy(
            update={"sender_name": sender.full_name if sender else None}
        )
        for message, sender in messages
    ]


@router.get("/doctors", response_model=list[PortalDoctorRead])
def list_my_assigned_doctors(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    doctors = CareTeamRepository(context.db).list_assigned_doctors(clinic_id, patient.id)
    repository = PatientPortalRepository(context.db)
    _audit_portal_action(
        repository,
        clinic_id=clinic_id,
        patient_id=patient.id,
        context=context,
        action="patient.portal.assigned_doctors.read",
        resource_type="care_team",
    )
    context.db.commit()
    return [
        {"staff_member_id": doctor.id, "full_name": doctor.full_name}
        for doctor in doctors
    ]


@router.get("/message-recipients", response_model=list[PortalMessageRecipientRead])
def list_message_recipients(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    doctors = CareTeamRepository(context.db).list_messageable_doctors(clinic_id, patient.id)
    doctor_ids = {doctor.id for doctor in doctors}
    candidates = StaffMemberRepository(context.db).list_message_recipients(clinic_id)
    return [
        {"staff_member_id": staff.id, "full_name": staff.full_name, "role": staff.role}
        for staff in candidates
        if staff.role == "receptionist" or staff.id in doctor_ids
    ]


@router.post("/messages", response_model=PortalMessageRead, status_code=status.HTTP_201_CREATED)
async def send_patient_message(
    clinic_id: UUID,
    body: PortalMessageCreate,
    context: AuthContext = Depends(require_clinic_role("patient")),
):
    patient = _get_linked_patient(clinic_id, context)
    repository = PatientPortalRepository(context.db)
    target = StaffMemberRepository(context.db).get_for_clinic(clinic_id, body.target_staff_member_id)
    if target is None or not target.is_active:
        raise HTTPException(status_code=404, detail="Active clinic staff member not found.")
    if body.target_role == "doctor":
        target = next(
            (doctor for doctor in CareTeamRepository(context.db).list_messageable_doctors(clinic_id, patient.id)
             if doctor.id == target.id),
            None,
        )
        if target is None:
            raise HTTPException(
                status_code=403,
                detail="You can message a doctor on your care team or one you have an upcoming or recent appointment with.",
            )
    elif target.role != "receptionist":
        raise HTTPException(status_code=403, detail="You can message only an active clinic receptionist or assigned doctor.")
    message = Message(
        clinic_id=clinic_id,
        patient_id=patient.id,
        channel="portal",
        direction="inbound",
        body=body.body.strip(),
        status="needs_review",
        triage_level=_triage_message(body.body),
        assigned_staff_id=target.id,
    )
    repository.add(message)
    context.db.flush()
    repository.add(OutboxEvent(
        clinic_id=clinic_id,
        event_type="patient.message.received",
        aggregate_type="message",
        aggregate_id=str(message.id),
        payload={
            "message_id": str(message.id),
            "patient_id": str(patient.id),
            "target_staff_member_id": str(target.id),
            "target_role": target.role,
            "triage_level": message.triage_level,
        },
    ))
    recipient_user_id = staff_user(context.db, clinic_id, target.id)
    if recipient_user_id:
        notify_users(
            context.db, clinic_id=clinic_id, recipient_user_ids=[recipient_user_id],
            actor_user_id=context.user.id, event_type="patient.message.received",
            title="New patient message", body="A patient sent your clinic a secure message.",
            resource_type="message", resource_id=message.id, target_page="Messages",
        )
    _audit_portal_action(
        repository, clinic_id=clinic_id, patient_id=patient.id, context=context,
        action="patient.portal.message.sent", resource_type="message",
        resource_id=str(message.id),
    )
    # SRS FR-30: a possible emergency alerts on-call staff at once, not only the
    # person the patient wrote to.
    alert_user_ids: list = []
    if message.triage_level == "emergency":
        alert_user_ids, any_on_call = on_call_recipients(context.db, clinic_id)
        patient_name = f"{patient.first_name} {patient.last_name}"
        notify_users(
            context.db, clinic_id=clinic_id, recipient_user_ids=alert_user_ids,
            actor_user_id=context.user.id, event_type="patient.message.emergency",
            title=f"Emergency: message from {patient_name}",
            body="This patient's message mentions possible emergency symptoms. Read it now and contact the patient.",
            resource_type="message", resource_id=message.id, target_page="Messages",
        )
        repository.add(OutboxEvent(
            clinic_id=clinic_id,
            event_type="patient.message.emergency_alert",
            aggregate_type="message",
            aggregate_id=str(message.id),
            payload={"message_id": str(message.id), "patient_id": str(patient.id),
                     "alerted_users": len(alert_user_ids), "on_call_staff": any_on_call},
        ))
        _audit_portal_action(
            repository, clinic_id=clinic_id, patient_id=patient.id, context=context,
            action="patient.message.emergency_alert_sent", resource_type="message",
            resource_id=str(message.id),
        )
        logger.warning("Emergency patient message %s: alerted %d staff (on call: %s)",
                       message.id, len(alert_user_ids), any_on_call)
    context.db.commit()
    context.db.refresh(message)
    if alert_user_ids:
        await message_realtime_hub.publish(clinic_id, alert_user_ids, {
            "type": "emergency.alert",
            "message_id": str(message.id),
            "patient_id": str(patient.id),
            "patient_name": f"{patient.first_name} {patient.last_name}",
            "created_at": message.created_at.isoformat(),
        })
    await message_realtime_hub.publish(
        clinic_id,
        [recipient_user_id] if recipient_user_id else [],
        {
            "type": "message.created",
            "channel": "patient",
            "message": {
                "id": str(message.id),
                "patient_id": str(patient.id),
                "patient_name": f"{patient.first_name} {patient.last_name}",
                "sender_name": f"{patient.first_name} {patient.last_name}",
                "direction": message.direction,
                "channel": message.channel,
                "body": message.body,
                "status": message.status,
                "triage_level": message.triage_level,
                "assigned_staff_id": str(target.id),
                "sender_staff_id": None,
                "reply_to_message_id": None,
                "created_at": message.created_at.isoformat(),
            },
        },
    )
    result = PortalMessageRead.model_validate(message).model_dump()
    result["confirmation"] = "Your message was sent to the clinic for staff review."
    if message.triage_level == "emergency":
        result["safety_notice"] = (
            "If you may be in immediate danger, contact your local emergency service now. "
            "Your message has been marked urgent for clinic staff."
        )
    return result
