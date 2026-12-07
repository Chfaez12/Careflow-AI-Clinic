"""Clinic-scoped care-team assignments."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.appointment import Appointment
from app.models.care_team_assignment import CareTeamAssignment
from app.models.clinic_membership import ClinicMembership
from app.models.message import Message
from app.models.patient import Patient
from app.models.staff_member import StaffMember
from app.models.user import UserProfile

# How long after an appointment a patient can still message that (non care-team) doctor.
MESSAGE_AFTER_APPOINTMENT = timedelta(days=30)


class CareTeamRepository:
    def __init__(self, session: Session):
        self.session = session

    def list_for_staff(self, clinic_id: UUID, staff_member_id: UUID) -> list[CareTeamAssignment]:
        return self.session.query(CareTeamAssignment).filter_by(
            clinic_id=clinic_id,
            staff_member_id=staff_member_id,
        ).all()

    def list_assignments(self, clinic_id: UUID, patient_id: UUID | None = None):
        query = self.session.query(CareTeamAssignment, StaffMember).join(
            StaffMember,
            (StaffMember.id == CareTeamAssignment.staff_member_id)
            & (StaffMember.clinic_id == clinic_id),
        ).filter(CareTeamAssignment.clinic_id == clinic_id)
        if patient_id is not None:
            query = query.filter(CareTeamAssignment.patient_id == patient_id)
        return query.order_by(StaffMember.full_name.asc()).all()

    def list_eligible_staff(self, clinic_id: UUID):
        return self.session.query(StaffMember).join(
            UserProfile, UserProfile.id == StaffMember.auth_user_id,
        ).join(
            ClinicMembership,
            (ClinicMembership.user_id == StaffMember.auth_user_id)
            & (ClinicMembership.clinic_id == clinic_id),
        ).filter(
            StaffMember.clinic_id == clinic_id,
            StaffMember.is_active.is_(True),
            StaffMember.role.in_(("doctor", "nurse")),
            UserProfile.is_active.is_(True),
            UserProfile.deleted_at.is_(None),
            ClinicMembership.status == "active",
            ClinicMembership.role == StaffMember.role,
        ).order_by(StaffMember.full_name.asc()).all()

    def list_patients_for_staff(self, clinic_id: UUID, staff_member_id: UUID) -> list[Patient]:
        return self.session.query(Patient).join(
            CareTeamAssignment,
            CareTeamAssignment.patient_id == Patient.id,
        ).filter(
            CareTeamAssignment.clinic_id == clinic_id,
            CareTeamAssignment.staff_member_id == staff_member_id,
            Patient.clinic_id == clinic_id,
        ).order_by(Patient.last_name, Patient.first_name).all()

    def has_assignment(self, clinic_id: UUID, patient_id: UUID, staff_member_id: UUID) -> bool:
        return self.session.query(CareTeamAssignment.id).filter_by(
            clinic_id=clinic_id,
            patient_id=patient_id,
            staff_member_id=staff_member_id,
        ).first() is not None

    def list_assigned_doctors(self, clinic_id: UUID, patient_id: UUID) -> list[StaffMember]:
        return self.session.query(StaffMember).join(
            CareTeamAssignment,
            CareTeamAssignment.staff_member_id == StaffMember.id,
        ).join(
            UserProfile,
            UserProfile.id == StaffMember.auth_user_id,
        ).join(
            ClinicMembership,
            (ClinicMembership.user_id == UserProfile.id)
            & (ClinicMembership.clinic_id == clinic_id),
        ).filter(
            CareTeamAssignment.clinic_id == clinic_id,
            CareTeamAssignment.patient_id == patient_id,
            StaffMember.clinic_id == clinic_id,
            StaffMember.role == "doctor",
            StaffMember.is_active.is_(True),
            UserProfile.is_active.is_(True),
            UserProfile.deleted_at.is_(None),
            ClinicMembership.role == "doctor",
            ClinicMembership.status == "active",
        ).order_by(StaffMember.full_name.asc()).all()

    def list_appointment_doctors(self, clinic_id: UUID, patient_id: UUID, *, since: datetime) -> list[StaffMember]:
        """Active doctors the patient has a non-cancelled appointment with, starting after `since`.

        Patients may book any doctor, so they must also be able to message the doctor
        they booked, even if that doctor is not on their care team.
        """
        return self.session.query(StaffMember).join(
            Appointment,
            (Appointment.assigned_staff_id == StaffMember.id)
            & (Appointment.clinic_id == clinic_id)
            & (Appointment.patient_id == patient_id),
        ).join(
            UserProfile,
            UserProfile.id == StaffMember.auth_user_id,
        ).join(
            ClinicMembership,
            (ClinicMembership.user_id == UserProfile.id)
            & (ClinicMembership.clinic_id == clinic_id),
        ).filter(
            Appointment.starts_at >= since,
            Appointment.status.notin_(("cancelled", "void")),
            StaffMember.clinic_id == clinic_id,
            StaffMember.role == "doctor",
            StaffMember.is_active.is_(True),
            UserProfile.is_active.is_(True),
            UserProfile.deleted_at.is_(None),
            ClinicMembership.role == "doctor",
            ClinicMembership.status == "active",
        ).distinct().all()

    def list_replying_doctors(self, clinic_id: UUID, patient_id: UUID, *, since: datetime) -> list[StaffMember]:
        """Active doctors who sent this patient a portal message since `since`
        (for example a doctor who answered their emergency message)."""
        return self.session.query(StaffMember).join(
            Message,
            (Message.sender_staff_id == StaffMember.id)
            & (Message.clinic_id == clinic_id)
            & (Message.patient_id == patient_id),
        ).filter(
            Message.direction == "outbound",
            Message.created_at >= since,
            StaffMember.clinic_id == clinic_id,
            StaffMember.role == "doctor",
            StaffMember.is_active.is_(True),
        ).distinct().all()

    def list_message_patient_ids(self, clinic_id: UUID, staff_member_id: UUID, *, since: datetime) -> list[UUID]:
        """Patients whose messages were assigned to this staff member since `since`."""
        return [row[0] for row in self.session.query(Message.patient_id).filter(
            Message.clinic_id == clinic_id,
            Message.assigned_staff_id == staff_member_id,
            Message.patient_id.is_not(None),
            Message.created_at >= since,
        ).distinct().all()]

    def list_messageable_doctors(self, clinic_id: UUID, patient_id: UUID) -> list[StaffMember]:
        """Care-team doctors, doctors with an upcoming or recent (last 30 days)
        appointment, and doctors who wrote to the patient in the last 30 days."""
        since = datetime.now(timezone.utc) - MESSAGE_AFTER_APPOINTMENT
        doctors = {doctor.id: doctor for doctor in self.list_assigned_doctors(clinic_id, patient_id)}
        for doctor in self.list_appointment_doctors(clinic_id, patient_id, since=since):
            doctors.setdefault(doctor.id, doctor)
        for doctor in self.list_replying_doctors(clinic_id, patient_id, since=since):
            doctors.setdefault(doctor.id, doctor)
        return sorted(doctors.values(), key=lambda doctor: doctor.full_name or "")

    def get_assigned_doctor(
        self,
        clinic_id: UUID,
        patient_id: UUID,
        staff_member_id: UUID,
    ) -> StaffMember | None:
        return next(
            (item for item in self.list_assigned_doctors(clinic_id, patient_id)
             if item.id == staff_member_id),
            None,
        )

    def get(self, clinic_id: UUID, assignment_id: UUID) -> CareTeamAssignment | None:
        return self.session.query(CareTeamAssignment).filter_by(
            clinic_id=clinic_id,
            id=assignment_id,
        ).first()

    def add(self, assignment: CareTeamAssignment) -> None:
        self.session.add(assignment)

    def delete(self, assignment: CareTeamAssignment) -> None:
        self.session.delete(assignment)
