from uuid import UUID

from sqlalchemy.orm import Session

from app.models.clinic_subscription import ClinicSubscription


class SubscriptionRepository:
    def __init__(self, session: Session):
        self.session = session

    def get_for_clinic(self, clinic_id: UUID) -> ClinicSubscription | None:
        return self.session.query(ClinicSubscription).filter_by(clinic_id=clinic_id).one_or_none()

    def get_by_customer(self, customer_id: str) -> ClinicSubscription | None:
        return self.session.query(ClinicSubscription).filter_by(stripe_customer_id=customer_id).one_or_none()

    def get_or_create(self, clinic_id: UUID) -> ClinicSubscription:
        record = self.get_for_clinic(clinic_id)
        if record is None:
            record = ClinicSubscription(clinic_id=clinic_id)
            self.session.add(record)
            self.session.flush()
        return record
