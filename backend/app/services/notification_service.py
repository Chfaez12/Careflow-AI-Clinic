from uuid import UUID

from sqlalchemy.orm import Session

from app.models.clinic_membership import ClinicMembership
from app.models.notification import Notification
from app.models.staff_member import StaffMember
from app.models.user import UserProfile


def notify_users(
    session: Session,
    *,
    clinic_id: UUID | None,
    recipient_user_ids: list[UUID],
    event_type: str,
    title: str,
    body: str,
    resource_type: str | None = None,
    resource_id: UUID | str | None = None,
    target_page: str | None = None,
    actor_user_id: UUID | None = None,
) -> None:
    unique_ids = {user_id for user_id in recipient_user_ids if user_id and user_id != actor_user_id}
    if not unique_ids:
        return
    session.add_all([
        Notification(
            clinic_id=clinic_id,
            recipient_user_id=user_id,
            actor_user_id=actor_user_id,
            event_type=event_type,
            title=title,
            body=body[:2000],
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id else None,
            target_page=target_page,
        )
        for user_id in unique_ids
    ])


def notify_platform_admins(
    session: Session,
    *,
    actor_user_id: UUID,
    event_type: str,
    title: str,
    body: str,
    resource_type: str | None = None,
    resource_id: UUID | str | None = None,
    target_page: str | None = None,
) -> None:
    user_ids = [row[0] for row in session.query(UserProfile.id).filter(
        UserProfile.is_super_admin.is_(True),
        UserProfile.is_active.is_(True),
        UserProfile.deleted_at.is_(None),
    ).all()]
    notify_users(
        session, clinic_id=None, recipient_user_ids=user_ids,
        actor_user_id=actor_user_id, event_type=event_type, title=title,
        body=body, resource_type=resource_type, resource_id=resource_id,
        target_page=target_page,
    )


def clinic_members(
    session: Session,
    clinic_id: UUID,
    roles: tuple[str, ...],
) -> list[UUID]:
    if not roles:
        return []
    return [row[0] for row in session.query(ClinicMembership.user_id)
        .join(UserProfile, UserProfile.id == ClinicMembership.user_id)
        .filter(
            ClinicMembership.clinic_id == clinic_id,
            ClinicMembership.status == "active",
            ClinicMembership.role.in_(roles),
            UserProfile.is_active.is_(True),
            UserProfile.deleted_at.is_(None),
        ).all()]


def staff_user(session: Session, clinic_id: UUID, staff_member_id: UUID | None) -> UUID | None:
    if not staff_member_id:
        return None
    row = session.query(StaffMember.auth_user_id).join(
        ClinicMembership,
        (ClinicMembership.user_id == StaffMember.auth_user_id)
        & (ClinicMembership.clinic_id == StaffMember.clinic_id),
    ).join(UserProfile, UserProfile.id == StaffMember.auth_user_id).filter(
        StaffMember.id == staff_member_id,
        StaffMember.clinic_id == clinic_id,
        StaffMember.is_active.is_(True),
        ClinicMembership.status == "active",
        UserProfile.is_active.is_(True),
        UserProfile.deleted_at.is_(None),
    ).first()
    return row[0] if row else None


def patient_user(session: Session, clinic_id: UUID, patient_id: UUID) -> UUID | None:
    row = session.query(ClinicMembership.user_id).join(
        UserProfile, UserProfile.id == ClinicMembership.user_id,
    ).filter(
        ClinicMembership.clinic_id == clinic_id,
        ClinicMembership.patient_id == patient_id,
        ClinicMembership.role == "patient",
        ClinicMembership.status == "active",
        UserProfile.is_active.is_(True),
        UserProfile.deleted_at.is_(None),
    ).first()
    return row[0] if row else None


def appointment_parties(session: Session, appointment) -> list[UUID]:
    recipients = clinic_members(session, appointment.clinic_id, ("clinic_admin", "receptionist"))
    doctor_user_id = staff_user(session, appointment.clinic_id, appointment.assigned_staff_id)
    if doctor_user_id:
        recipients.append(doctor_user_id)
    patient_user_id = patient_user(session, appointment.clinic_id, appointment.patient_id)
    if patient_user_id:
        recipients.append(patient_user_id)
    return recipients


def notify_appointment_change(
    session: Session,
    *,
    appointment,
    patient_name: str,
    actor_user_id: UUID,
    event_type: str,
    title: str,
    verb: str,
    additional_staff_member_ids: tuple[UUID, ...] = (),
) -> None:
    when = appointment.starts_at.strftime("%b %d, %Y at %H:%M %Z")
    recipients = appointment_parties(session, appointment)
    recipients.extend(
        user_id for staff_id in additional_staff_member_ids
        if (user_id := staff_user(session, appointment.clinic_id, staff_id)) is not None
    )
    notify_users(
        session,
        clinic_id=appointment.clinic_id,
        recipient_user_ids=recipients,
        event_type=event_type,
        title=title,
        body=f"{patient_name}'s appointment {verb} for {when}.",
        resource_type="appointment",
        resource_id=appointment.id,
        target_page="Appointments",
        actor_user_id=actor_user_id,
    )


ON_CALL_ROLES = ("doctor",)
FALLBACK_ALERT_ROLES = ("doctor",)


def on_call_recipients(session: Session, clinic_id: UUID) -> tuple[list[UUID], bool]:
    """Users to alert about an emergency patient message, and whether anyone is on call.

    Only doctors are alerted: the doctors marked on call, or, if no doctor is on
    call, every active doctor, so an alert is never lost.
    """
    rows = (
        session.query(StaffMember.auth_user_id)
        .join(ClinicMembership, (ClinicMembership.user_id == StaffMember.auth_user_id)
              & (ClinicMembership.clinic_id == StaffMember.clinic_id))
        .join(UserProfile, UserProfile.id == StaffMember.auth_user_id)
        .filter(
            StaffMember.clinic_id == clinic_id,
            StaffMember.is_active.is_(True),
            StaffMember.is_on_call.is_(True),
            StaffMember.role.in_(ON_CALL_ROLES),
            ClinicMembership.status == "active",
            ClinicMembership.role == StaffMember.role,
            UserProfile.is_active.is_(True),
            UserProfile.deleted_at.is_(None),
        )
        .all()
    )
    on_call = list(dict.fromkeys(row[0] for row in rows))
    if on_call:
        return on_call, True
    return list(dict.fromkeys(clinic_members(session, clinic_id, FALLBACK_ALERT_ROLES))), False

