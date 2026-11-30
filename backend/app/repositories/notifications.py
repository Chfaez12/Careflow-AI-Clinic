from uuid import UUID

from sqlalchemy.orm import Session

from app.models.notification import Notification


class NotificationRepository:
    def __init__(self, db: Session):
        self.db = db

    def clear_for_user(self, recipient_user_id: UUID, clinic_id: UUID | None) -> int:
        deleted = (
            self.db.query(Notification)
            .filter_by(recipient_user_id=recipient_user_id, clinic_id=clinic_id)
            .delete(synchronize_session=False)
        )
        self.db.commit()
        return deleted
