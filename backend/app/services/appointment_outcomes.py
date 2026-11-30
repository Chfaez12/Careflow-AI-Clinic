"""Periodically mark appointments with no check-in or visit as not attended."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from app.database import SessionLocal
from app.models.outbox_event import OutboxEvent
from app.repositories.appointments import AppointmentRepository
from app.services.notification_service import appointment_parties, notify_users

logger = logging.getLogger(__name__)

NO_SHOW_GRACE_PERIOD = timedelta(minutes=15)
SWEEP_INTERVAL_SECONDS = 60


def mark_overdue_appointments_not_attended() -> int:
    """Persist no-show status for appointments past the grace period with no Visit."""
    session = SessionLocal()
    try:
        cutoff = datetime.now(timezone.utc) - NO_SHOW_GRACE_PERIOD
        repository = AppointmentRepository(session)
        appointments = repository.list_due_for_no_show(started_before=cutoff)
        for appointment in appointments:
            appointment.status = "no_show"
            session.add(OutboxEvent(
                clinic_id=appointment.clinic_id,
                event_type="appointment.no_show",
                aggregate_type="appointment",
                aggregate_id=str(appointment.id),
                payload={
                    "appointment_id": str(appointment.id),
                    "patient_id": str(appointment.patient_id),
                    "assigned_staff_id": str(appointment.assigned_staff_id) if appointment.assigned_staff_id else None,
                    "status": "no_show",
                },
            ))
            notify_users(
                session,
                clinic_id=appointment.clinic_id,
                recipient_user_ids=appointment_parties(session, appointment),
                event_type="appointment.no_show",
                title="Appointment marked not attended",
                body="The appointment was marked not attended because no visit was started within 15 minutes of its scheduled time.",
                resource_type="appointment",
                resource_id=appointment.id,
                target_page="Appointments",
            )
        session.commit()
        if appointments:
            logger.info("Marked %d overdue appointment(s) as not attended", len(appointments))
        return len(appointments)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


async def run_appointment_outcome_sweeper() -> None:
    """Run the no-show reconciliation loop for this API process."""
    while True:
        try:
            await asyncio.to_thread(mark_overdue_appointments_not_attended)
        except Exception:
            logger.exception("Could not reconcile overdue appointment outcomes")
        await asyncio.sleep(SWEEP_INTERVAL_SECONDS)
