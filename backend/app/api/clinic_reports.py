"""Clinic owner reports for the clinic admin dashboard: revenue and operations."""

from datetime import date, datetime, time, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_

from app.dependencies.auth import AuthContext, require_clinic_role
from app.models.appointment import Appointment
from app.models.claim import Claim
from app.models.claim_payment import ClaimPayment
from app.models.clinic import Clinic
from app.models.clinic_business_hour import ClinicBusinessHour
from app.models.doctor_availability import DoctorAvailability
from app.models.staff_member import StaffMember
from app.models.visit import Visit
from app.repositories.audit_events import AuditEventRepository
from app.services.operations_report import AppointmentRow, AvailabilityRow, VisitRow, build_operations_report
from app.services.revenue_report import ClaimRow, PaymentRow, build_revenue_report, money
from app.services.scheduling_service import clinic_zone

router = APIRouter(prefix="/auth/clinics/{clinic_id}/reports", tags=["Clinic Reports"])

MAX_PERIOD_DAYS = 731


def _default_start(today: date) -> date:
    """First day of the month five months ago: a six-month view including this month."""
    year, month = today.year, today.month - 5
    while month < 1:
        year, month = year - 1, month + 12
    return date(year, month, 1)


@router.get("/revenue")
def revenue_report(
    clinic_id: UUID,
    start: date | None = Query(default=None, description="First day of the period (clinic local date)."),
    end: date | None = Query(default=None, description="Last day of the period, inclusive."),
    doctor_id: UUID | None = Query(default=None, description="Only claims for this doctor's visits."),
    context: AuthContext = Depends(require_clinic_role("clinic_admin")),
):
    clinic = context.db.get(Clinic, clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    zone = clinic_zone(clinic)
    today = datetime.now(zone).date()
    end = end or today
    start = start or _default_start(end)
    if start > end:
        raise HTTPException(status_code=422, detail="The start date must be on or before the end date.")
    if (end - start).days > MAX_PERIOD_DAYS:
        raise HTTPException(status_code=422, detail="Choose a period of two years or less.")
    period_start = datetime.combine(start, time.min, tzinfo=zone)
    period_end = datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone)

    doctors = (
        context.db.query(StaffMember.id, StaffMember.full_name)
        .filter(StaffMember.clinic_id == clinic_id, StaffMember.role == "doctor")
        .order_by(StaffMember.full_name.asc())
        .all()
    )
    if doctor_id is not None and doctor_id not in {row.id for row in doctors}:
        raise HTTPException(status_code=404, detail="Doctor not found in this clinic.")

    query = (
        context.db.query(Claim, Visit.clinician_staff_id, StaffMember.full_name)
        .outerjoin(Visit, (Visit.id == Claim.visit_id) & (Visit.clinic_id == clinic_id))
        .outerjoin(StaffMember, (StaffMember.id == Visit.clinician_staff_id) & (StaffMember.clinic_id == clinic_id))
        .filter(Claim.clinic_id == clinic_id, Claim.status != "void", Claim.created_at < period_end)
    )
    if doctor_id is not None:
        query = query.filter(Visit.clinician_staff_id == doctor_id)
    claims = [
        ClaimRow(
            id=claim.id,
            status=claim.status,
            billing_type=claim.billing_type or "insurance",
            amount=money(claim.amount),
            payer_paid_amount=money(claim.payer_paid_amount),
            patient_responsibility=money(claim.patient_responsibility),
            created_at=claim.created_at,
            adjudicated_at=claim.adjudicated_at,
            visit_id=claim.visit_id,
            doctor_id=doctor_staff_id,
            doctor_name=doctor_name,
        )
        for claim, doctor_staff_id, doctor_name in query.all()
    ]
    claim_ids = [claim.id for claim in claims]
    payments = []
    if claim_ids:
        payments = [
            PaymentRow(claim_id=row.claim_id, amount=money(row.amount), received_at=row.received_at)
            for row in context.db.query(ClaimPayment.claim_id, ClaimPayment.amount, ClaimPayment.received_at)
            .filter(ClaimPayment.clinic_id == clinic_id, ClaimPayment.claim_id.in_(claim_ids))
            .all()
        ]

    report = build_revenue_report(claims, payments, period_start=period_start, period_end=period_end, zone=zone)
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id,
        actor_user_id=context.user.id,
        action="clinic.reports.revenue.read",
        resource_type="revenue_report",
        details={"start": start.isoformat(), "end": end.isoformat(),
                 "doctor_id": str(doctor_id) if doctor_id else None},
    )
    context.db.commit()
    return {
        **report,
        "period": {"start": start, "end": end, "timezone": str(zone)},
        "filters": {"doctor_id": doctor_id},
        "doctors": [{"id": row.id, "full_name": row.full_name} for row in doctors],
    }


@router.get("/operations")
def operations_report(
    clinic_id: UUID,
    start: date | None = Query(default=None, description="First day of the period (clinic local date)."),
    end: date | None = Query(default=None, description="Last day of the period, inclusive."),
    doctor_id: UUID | None = Query(default=None, description="Only this doctor's appointments and visits."),
    context: AuthContext = Depends(require_clinic_role("clinic_admin")),
):
    """Wait times, no-show rate and doctor utilization (SRS FR-46)."""
    clinic = context.db.get(Clinic, clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    zone = clinic_zone(clinic)
    end = end or datetime.now(zone).date()
    start = start or _default_start(end)
    if start > end:
        raise HTTPException(status_code=422, detail="The start date must be on or before the end date.")
    if (end - start).days > MAX_PERIOD_DAYS:
        raise HTTPException(status_code=422, detail="Choose a period of two years or less.")
    period_start = datetime.combine(start, time.min, tzinfo=zone)
    period_end = datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone)

    doctor_rows = (
        context.db.query(StaffMember.id, StaffMember.full_name)
        .filter(StaffMember.clinic_id == clinic_id, StaffMember.role == "doctor")
        .order_by(StaffMember.full_name.asc())
        .all()
    )
    if doctor_id is not None and doctor_id not in {row.id for row in doctor_rows}:
        raise HTTPException(status_code=404, detail="Doctor not found in this clinic.")
    doctors = {row.id: row.full_name for row in doctor_rows if doctor_id is None or row.id == doctor_id}

    appointment_query = context.db.query(
        Appointment.id, Appointment.assigned_staff_id, Appointment.starts_at, Appointment.ends_at, Appointment.status,
    ).filter(Appointment.clinic_id == clinic_id, Appointment.starts_at >= period_start, Appointment.starts_at < period_end)
    if doctor_id is not None:
        appointment_query = appointment_query.filter(Appointment.assigned_staff_id == doctor_id)
    appointments = [
        AppointmentRow(id=row.id, doctor_id=row.assigned_staff_id, starts_at=row.starts_at,
                       ends_at=row.ends_at, status=row.status)
        for row in appointment_query.all()
    ]

    visit_query = (
        context.db.query(Visit.clinician_staff_id, Visit.started_at, Visit.in_room_at,
                         Visit.consultation_started_at, Appointment.starts_at.label("scheduled_at"))
        .outerjoin(Appointment, (Appointment.id == Visit.appointment_id) & (Appointment.clinic_id == clinic_id))
        .filter(Visit.clinic_id == clinic_id, Visit.started_at >= period_start, Visit.started_at < period_end)
    )
    if doctor_id is not None:
        visit_query = visit_query.filter(Visit.clinician_staff_id == doctor_id)
    visits = [
        VisitRow(doctor_id=row.clinician_staff_id, arrived_at=row.started_at, scheduled_at=row.scheduled_at,
                 in_room_at=row.in_room_at, consultation_started_at=row.consultation_started_at)
        for row in visit_query.all()
    ]

    rule_query = context.db.query(DoctorAvailability).filter(
        DoctorAvailability.clinic_id == clinic_id,
        DoctorAvailability.is_active.is_(True),
        DoctorAvailability.effective_from <= end,
        or_(DoctorAvailability.effective_to.is_(None), DoctorAvailability.effective_to >= start),
    )
    if doctor_id is not None:
        rule_query = rule_query.filter(DoctorAvailability.staff_member_id == doctor_id)
    availability = [
        AvailabilityRow(doctor_id=rule.staff_member_id, weekday=rule.weekday, starts_at=rule.starts_at,
                        ends_at=rule.ends_at, effective_from=rule.effective_from, effective_to=rule.effective_to)
        for rule in rule_query.all()
        if rule.staff_member_id in doctors
    ]
    business_hours = {
        row.weekday: None if row.is_closed or row.opens_at is None or row.closes_at is None else (row.opens_at, row.closes_at)
        for row in context.db.query(ClinicBusinessHour).filter(ClinicBusinessHour.clinic_id == clinic_id).all()
    }

    report = build_operations_report(appointments=appointments, visits=visits, availability=availability,
                                     business_hours=business_hours, doctors=doctors, start=start, end=end, zone=zone)
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id,
        actor_user_id=context.user.id,
        action="clinic.reports.operations.read",
        resource_type="operations_report",
        details={"start": start.isoformat(), "end": end.isoformat(),
                 "doctor_id": str(doctor_id) if doctor_id else None},
    )
    context.db.commit()
    return {
        **report,
        "period": {"start": start, "end": end, "timezone": str(zone)},
        "filters": {"doctor_id": doctor_id},
        "doctors": [{"id": row.id, "full_name": row.full_name} for row in doctor_rows],
    }
