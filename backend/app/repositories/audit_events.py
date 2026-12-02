"""Audit event write helpers for staff portal APIs."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import event, insert
from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent

# Audit rows recorded during a request are written together in one INSERT when the
# request commits. The database is far from the API server, so writing one row per
# round trip made list pages slower with every row they returned.
_PENDING_AUDIT_KEY = "careflow_pending_audit_events"
_AUDIT_BATCH_SIZE = 500


@event.listens_for(Session, "before_commit")
def _write_pending_audit_events(session: Session) -> None:
    rows = session.info.pop(_PENDING_AUDIT_KEY, None)
    if not rows:
        return
    # Write the request's other changes first, so audit rows can reference records
    # (for example a new patient) created earlier in the same request.
    session.flush()
    connection = session.connection()
    table = AuditEvent.__table__
    for start in range(0, len(rows), _AUDIT_BATCH_SIZE):
        connection.execute(insert(table).values(rows[start:start + _AUDIT_BATCH_SIZE]))


@event.listens_for(Session, "after_soft_rollback")
def _discard_pending_audit_events(session: Session, previous_transaction) -> None:
    # A rolled-back request must not write its audit rows later on a reused session.
    session.info.pop(_PENDING_AUDIT_KEY, None)


class AuditEventRepository:
    def __init__(self, session: Session):
        self.session = session

    def record(
        self,
        *,
        clinic_id: UUID,
        actor_user_id: UUID,
        action: str,
        resource_type: str,
        resource_id: str | None = None,
        patient_id: UUID | None = None,
        details: dict | None = None,
    ) -> None:
        self.session.info.setdefault(_PENDING_AUDIT_KEY, []).append({
            "id": uuid4(),
            "clinic_id": clinic_id,
            "actor_user_id": actor_user_id,
            "patient_id": patient_id,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "details": details or {"source": "staff_portal"},
        })

    def list_events(
        self,
        clinic_id: UUID,
        *,
        patient_id: UUID | None = None,
        actor_user_id: UUID | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        from_at: datetime | None = None,
        to_at: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AuditEvent]:
        query = self.session.query(AuditEvent).filter(AuditEvent.clinic_id == clinic_id)
        if patient_id is not None:
            query = query.filter(AuditEvent.patient_id == patient_id)
        if actor_user_id is not None:
            query = query.filter(AuditEvent.actor_user_id == actor_user_id)
        if action:
            query = query.filter(AuditEvent.action == action)
        if resource_type:
            query = query.filter(AuditEvent.resource_type == resource_type)
        if from_at is not None:
            query = query.filter(AuditEvent.created_at >= from_at)
        if to_at is not None:
            query = query.filter(AuditEvent.created_at < to_at)
        return query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit).offset(offset).all()

    def list_patient_export(self, clinic_id: UUID, patient_id: UUID) -> list[AuditEvent]:
        return self.session.query(AuditEvent).filter(
            AuditEvent.clinic_id == clinic_id,
            AuditEvent.patient_id == patient_id,
        ).order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc()).all()
