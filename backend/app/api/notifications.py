from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from app.dependencies.auth import AuthContext, require_clinic_role, require_platform_admin
from app.models.notification import Notification
from app.repositories.notifications import NotificationRepository
from app.schemas.notification import NotificationList, NotificationRead
from app.services.account_service import MEMBER_ROLES


router = APIRouter(prefix="/auth/clinics/{clinic_id}/notifications", tags=["Notifications"])
platform_router = APIRouter(prefix="/auth/platform/notifications", tags=["Notifications"])


@router.get("", response_model=NotificationList)
async def list_notifications(
    clinic_id: UUID,
    limit: int = Query(default=30, ge=1, le=100),
    context: AuthContext = Depends(require_clinic_role(*MEMBER_ROLES)),
):
    base = context.db.query(Notification).filter_by(
        clinic_id=clinic_id,
        recipient_user_id=context.user.id,
    )
    unread_count = base.filter(Notification.read_at.is_(None)).count()
    items = base.order_by(Notification.created_at.desc()).limit(limit).all()
    return {"items": items, "unread_count": unread_count}


@router.patch("/{notification_id}/read", response_model=NotificationRead)
async def read_notification(
    clinic_id: UUID,
    notification_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*MEMBER_ROLES)),
):
    notification = context.db.query(Notification).filter_by(
        id=notification_id,
        clinic_id=clinic_id,
        recipient_user_id=context.user.id,
    ).first()
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    if notification.read_at is None:
        notification.read_at = datetime.now(timezone.utc)
        context.db.commit()
        context.db.refresh(notification)
    return notification


@router.post("/read-all")
async def read_all_notifications(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*MEMBER_ROLES)),
):
    updated = context.db.query(Notification).filter_by(
        clinic_id=clinic_id,
        recipient_user_id=context.user.id,
        read_at=None,
    ).update({Notification.read_at: datetime.now(timezone.utc)}, synchronize_session=False)
    context.db.commit()
    return {"marked_read": updated}


@router.delete("/clear-all")
async def clear_notifications(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role(*MEMBER_ROLES)),
):
    deleted = NotificationRepository(context.db).clear_for_user(
        recipient_user_id=context.user.id,
        clinic_id=clinic_id,
    )
    return {"deleted": deleted}


@platform_router.get("", response_model=NotificationList)
async def list_platform_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    context: AuthContext = Depends(require_platform_admin),
):
    base = context.db.query(Notification).filter_by(
        clinic_id=None,
        recipient_user_id=context.user.id,
    )
    unread_count = base.filter(Notification.read_at.is_(None)).count()
    return {"items": base.order_by(Notification.created_at.desc()).limit(limit).all(), "unread_count": unread_count}


@platform_router.patch("/{notification_id}/read", response_model=NotificationRead)
async def read_platform_notification(
    notification_id: UUID,
    context: AuthContext = Depends(require_platform_admin),
):
    notification = context.db.query(Notification).filter_by(
        id=notification_id,
        clinic_id=None,
        recipient_user_id=context.user.id,
    ).first()
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    if notification.read_at is None:
        notification.read_at = datetime.now(timezone.utc)
        context.db.commit()
        context.db.refresh(notification)
    return notification


@platform_router.post("/read-all")
async def read_all_platform_notifications(
    context: AuthContext = Depends(require_platform_admin),
):
    updated = context.db.query(Notification).filter_by(
        clinic_id=None,
        recipient_user_id=context.user.id,
        read_at=None,
    ).update({Notification.read_at: datetime.now(timezone.utc)}, synchronize_session=False)
    context.db.commit()
    return {"marked_read": updated}


@platform_router.delete("/clear-all")
async def clear_platform_notifications(
    context: AuthContext = Depends(require_platform_admin),
):
    deleted = NotificationRepository(context.db).clear_for_user(
        recipient_user_id=context.user.id,
        clinic_id=None,
    )
    return {"deleted": deleted}
