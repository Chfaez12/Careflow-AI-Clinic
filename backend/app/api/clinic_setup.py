"""Clinic profile, onboarding, hours, rooms and doctor availability APIs."""

from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError

from app.dependencies.auth import AuthContext, require_clinic_role
from app.models.clinic_room import ClinicRoom
from app.repositories.audit_events import AuditEventRepository
from app.repositories.appointments import AppointmentRepository
from app.repositories.clinic_setup import ClinicSetupRepository
from app.repositories.clinics import ClinicRepository
from app.schemas.clinic_setup import (
    BusinessHoursReplace,
    ClinicProfileUpdate,
    RoomCreate,
    RoomRead,
    RoomUpdate,
)


router = APIRouter(prefix="/auth/clinics/{clinic_id}/setup", tags=["Clinic Setup"])


def _clinic(clinic_id: UUID, context: AuthContext):
    clinic = ClinicRepository(context.db).get(clinic_id)
    if clinic is None or not clinic.is_active:
        raise HTTPException(status_code=404, detail="Clinic not found or inactive.")
    return clinic


def _audit(context: AuthContext, clinic_id: UUID, action: str, resource_type: str, resource_id: UUID | None = None):
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id,
        actor_user_id=context.user.id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else None,
        details={"source": "clinic_setup_api"},
    )


@router.get("/profile")
async def get_clinic_setup_profile(clinic_id: UUID, context: AuthContext = Depends(require_clinic_role("clinic_admin"))):
    clinic = _clinic(clinic_id, context)
    return {"id": clinic.id, "name": clinic.name, "slug": clinic.slug, "email": clinic.email,
            "phone": clinic.phone, "address": clinic.address, "timezone": clinic.timezone}


@router.patch("/profile")
async def update_clinic_setup_profile(clinic_id: UUID, body: ClinicProfileUpdate, context: AuthContext = Depends(require_clinic_role("clinic_admin"))):
    clinic = _clinic(clinic_id, context)
    values = body.model_dump(exclude_unset=True)
    if any(key in values and values[key] is None for key in ("name", "timezone")):
        raise HTTPException(status_code=422, detail="Clinic name and timezone cannot be cleared.")
    if "timezone" in values and values["timezone"]:
        try:
            ZoneInfo(values["timezone"])
        except ZoneInfoNotFoundError as exc:
            raise HTTPException(status_code=422, detail="timezone must be a valid IANA timezone name.") from exc
    for key, value in values.items():
        setattr(clinic, key, value)
    _audit(context, clinic_id, "clinic.setup.profile_updated", "clinic", clinic_id)
    context.db.commit()
    context.db.refresh(clinic)
    return {"id": clinic.id, "name": clinic.name, "slug": clinic.slug, "email": clinic.email,
            "phone": clinic.phone, "address": clinic.address, "timezone": clinic.timezone}


@router.get("/onboarding")
async def get_clinic_onboarding_status(clinic_id: UUID, context: AuthContext = Depends(require_clinic_role("clinic_admin"))):
    clinic = _clinic(clinic_id, context)
    repository = ClinicSetupRepository(context.db)
    hours = repository.list_business_hours(clinic_id)
    counts = repository.setup_counts(clinic_id)
    checks = {
        "clinic_profile": bool(clinic.name and clinic.phone and clinic.address and clinic.timezone),
        "business_hours": len(hours) == 7,
        "active_doctor": counts["doctors"] > 0,
        "doctor_availability": counts["availability_rules"] > 0,
        "room_configured": counts["rooms"] > 0,
        "patient_record_imported": counts.get("imported_jobs", 0) > 0,
    }
    _audit(context, clinic_id, "clinic.setup.onboarding_read", "clinic_onboarding")
    context.db.commit()
    return {"complete": all(checks[key] for key in ("clinic_profile", "business_hours", "active_doctor", "doctor_availability")),
            "checklist": checks, "counts": counts}


@router.get("/appointments")
async def list_setup_appointments(
    clinic_id: UUID,
    day: date | None = None,
    view: str = Query(default="all", pattern="^(all|upcoming|past)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: AuthContext = Depends(require_clinic_role("clinic_admin")),
):
    clinic = _clinic(clinic_id, context)
    try:
        zone = ZoneInfo(clinic.timezone)
    except ZoneInfoNotFoundError:
        zone = timezone.utc
    repository = AppointmentRepository(context.db)
    if day is not None:
        starts_at = datetime.combine(day, time.min, tzinfo=zone)
        ends_at = starts_at + timedelta(days=1)
        rows = repository.list_for_period(clinic_id, starts_at, ends_at, limit=limit + 1, offset=offset)
    else:
        rows = repository.list_for_clinic_view(
            clinic_id, view, now=datetime.now(timezone.utc), limit=limit + 1, offset=offset
        )
    _audit(context, clinic_id, "clinic.setup.appointments_read", "appointment_collection")
    context.db.commit()
    return [
        {
            "id": appointment.id,
            "patient_id": patient.id,
            "patient_name": f"{patient.first_name} {patient.last_name}",
            "assigned_staff_id": appointment.assigned_staff_id,
            "room_id": appointment.room_id,
            "starts_at": appointment.starts_at,
            "ends_at": appointment.ends_at,
            "status": appointment.status,
            "reason": appointment.reason,
            "source": appointment.source,
        }
        for appointment, patient in rows
    ]


@router.get("/business-hours")
async def get_business_hours(clinic_id: UUID, context: AuthContext = Depends(require_clinic_role("clinic_admin"))):
    _clinic(clinic_id, context)
    return ClinicSetupRepository(context.db).list_business_hours(clinic_id)


@router.put("/business-hours")
async def replace_business_hours(clinic_id: UUID, body: BusinessHoursReplace, context: AuthContext = Depends(require_clinic_role("clinic_admin"))):
    _clinic(clinic_id, context)
    repository = ClinicSetupRepository(context.db)
    repository.replace_business_hours(clinic_id, [item.model_dump() for item in body.days])
    _audit(context, clinic_id, "clinic.setup.business_hours_updated", "business_hours")
    context.db.commit()
    return repository.list_business_hours(clinic_id)


@router.get("/rooms", response_model=list[RoomRead])
async def list_clinic_rooms(clinic_id: UUID, include_inactive: bool = False, context: AuthContext = Depends(require_clinic_role("clinic_admin"))):
    _clinic(clinic_id, context)
    return ClinicSetupRepository(context.db).list_rooms(clinic_id, active_only=not include_inactive)


@router.post("/rooms", response_model=RoomRead, status_code=status.HTTP_201_CREATED)
async def create_clinic_room(clinic_id: UUID, body: RoomCreate, context: AuthContext = Depends(require_clinic_role("clinic_admin"))):
    _clinic(clinic_id, context)
    room = ClinicRoom(clinic_id=clinic_id, name=body.name.strip(), room_type=body.room_type)
    repository = ClinicSetupRepository(context.db)
    repository.add_room(room)
    try:
        context.db.flush()
        _audit(context, clinic_id, "clinic.setup.room_created", "clinic_room", room.id)
        context.db.commit()
    except IntegrityError as exc:
        context.db.rollback()
        raise HTTPException(status_code=409, detail="A room with this name already exists in the clinic.") from exc
    context.db.refresh(room)
    return room


@router.patch("/rooms/{room_id}", response_model=RoomRead)
async def update_clinic_room(clinic_id: UUID, room_id: UUID, body: RoomUpdate, context: AuthContext = Depends(require_clinic_role("clinic_admin"))):
    _clinic(clinic_id, context)
    repository = ClinicSetupRepository(context.db)
    room = repository.get_room(clinic_id, room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="Room not found in this clinic.")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(room, key, value.strip() if key == "name" and value else value)
    try:
        _audit(context, clinic_id, "clinic.setup.room_updated", "clinic_room", room.id)
        context.db.commit()
    except IntegrityError as exc:
        context.db.rollback()
        raise HTTPException(status_code=409, detail="A room with this name already exists in the clinic.") from exc
    context.db.refresh(room)
    return room


@router.get("/doctors")
async def list_setup_doctors(clinic_id: UUID, context: AuthContext = Depends(require_clinic_role("clinic_admin"))):
    _clinic(clinic_id, context)
    return [{"staff_member_id": doctor.id, "full_name": doctor.full_name, "email": doctor.email}
            for doctor in ClinicSetupRepository(context.db).list_active_doctors(clinic_id)]
