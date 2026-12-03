"""Write platform (super admin) actions to the permanent platform audit trail."""

import logging
from uuid import UUID

from fastapi import Request
from sqlalchemy.orm import Session

from app.models.platform_audit_event import PlatformAuditEvent

logger = logging.getLogger(__name__)


def record_platform_action(
    db: Session,
    *,
    actor_user_id: UUID | None,  # None for scripts run by an operator
    action: str,
    target_type: str,
    target_id: object | None = None,
    clinic_id: UUID | None = None,
    details: dict | None = None,
    request: Request | None = None,
) -> None:
    """Add the event to the session; the caller's commit saves it with the change."""
    logger.info(
        "Platform action %s on %s %s by user %s",
        action, target_type, target_id if target_id is not None else "-", actor_user_id,
    )
    db.add(PlatformAuditEvent(
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        clinic_id=clinic_id,
        details=details or None,
        ip_address=(request.client.host if request is not None and request.client else None),
    ))
