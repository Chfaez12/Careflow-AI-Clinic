"""Announcements shown as a banner to every signed-in user."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import or_

from app.dependencies.auth import AuthContext, get_current_context
from app.models.platform_announcement import PlatformAnnouncement

router = APIRouter(prefix="/auth/announcements", tags=["Announcements"])


@router.get("")
def list_active_announcements(context: AuthContext = Depends(get_current_context)):
    now = datetime.now(timezone.utc)
    items = (
        context.db.query(PlatformAnnouncement)
        .filter(
            PlatformAnnouncement.is_active.is_(True),
            PlatformAnnouncement.starts_at <= now,
            or_(PlatformAnnouncement.ends_at.is_(None), PlatformAnnouncement.ends_at > now),
        )
        .order_by(PlatformAnnouncement.starts_at.desc())
        .limit(3)
        .all()
    )
    return [{"id": item.id, "message": item.message, "level": item.level, "ends_at": item.ends_at} for item in items]
