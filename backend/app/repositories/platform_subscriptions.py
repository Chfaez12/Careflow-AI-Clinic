from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.clinic import Clinic
from app.models.clinic_subscription import ClinicSubscription
from app.models.user import UserProfile


class PlatformSubscriptionRepository:
    def __init__(self, session: Session):
        self.session = session

    def summary(self) -> dict:
        counts = dict(
            self.session.query(ClinicSubscription.status, func.count(ClinicSubscription.id))
            .group_by(ClinicSubscription.status)
            .all()
        )
        return {
            "clinic_count": self.session.query(func.count(Clinic.id)).scalar() or 0,
            "user_count": self.session.query(func.count(UserProfile.id)).scalar() or 0,
            "subscription_count": sum(counts.values()),
            "status_counts": counts,
            "monthly_count": self.session.query(func.count(ClinicSubscription.id))
            .filter(ClinicSubscription.plan_interval == "month").scalar() or 0,
            "yearly_count": self.session.query(func.count(ClinicSubscription.id))
            .filter(ClinicSubscription.plan_interval == "year").scalar() or 0,
        }

    def list_subscriptions(
        self,
        *,
        search: str | None = None,
        status: str | None = None,
        interval: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[tuple[ClinicSubscription, Clinic]], int]:
        query = self.session.query(ClinicSubscription, Clinic).select_from(Clinic).outerjoin(
            ClinicSubscription, ClinicSubscription.clinic_id == Clinic.id
        )
        if search:
            pattern = f"%{search.strip()}%"
            query = query.filter(or_(
                Clinic.name.ilike(pattern),
                Clinic.email.ilike(pattern),
                Clinic.slug.ilike(pattern),
            ))
        if status == "not_subscribed":
            query = query.filter(ClinicSubscription.id.is_(None))
        elif status:
            query = query.filter(ClinicSubscription.status == status)
        if interval:
            query = query.filter(ClinicSubscription.plan_interval == interval)
        total = query.count()
        rows = query.order_by(func.coalesce(ClinicSubscription.updated_at, Clinic.created_at).desc()).offset(offset).limit(limit).all()
        return rows, total

    def get_for_clinic(self, clinic_id: UUID) -> tuple[ClinicSubscription | None, Clinic | None]:
        row = (
            self.session.query(ClinicSubscription, Clinic)
            .join(Clinic, Clinic.id == ClinicSubscription.clinic_id)
            .filter(ClinicSubscription.clinic_id == clinic_id)
            .one_or_none()
        )
        return row if row else (None, self.session.get(Clinic, clinic_id))

    def billable_subscriptions(self) -> list[ClinicSubscription]:
        return self.session.query(ClinicSubscription).filter(
            ClinicSubscription.status.in_(("active", "trialing"))
        ).all()
