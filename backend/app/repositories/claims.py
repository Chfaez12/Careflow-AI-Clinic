"""Billing claim data access."""

from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.claim import Claim
from app.models.claim_payment import ClaimPayment
from app.models.patient import Patient


class ClaimRepository:
    def __init__(self, session: Session):
        self.session = session

    def list_for_clinic(
        self,
        clinic_id: UUID,
        *,
        status: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[tuple[Claim, Patient]]:
        query = self.session.query(Claim, Patient).join(Patient, Patient.id == Claim.patient_id).filter(
            Claim.clinic_id == clinic_id,
            Patient.clinic_id == clinic_id,
        )
        if status:
            query = query.filter(Claim.status == status)
        if search:
            term = f"%{search.strip()}%"
            query = query.filter(or_(
                Patient.first_name.ilike(term),
                Patient.last_name.ilike(term),
                Claim.payer_claim_id.ilike(term),
                Claim.payer_name.ilike(term),
            ))
        return query.order_by(Claim.created_at.desc()).limit(limit).offset(offset).all()

    def get(self, clinic_id: UUID, claim_id: UUID, *, for_update: bool = False) -> Claim | None:
        query = self.session.query(Claim).filter_by(clinic_id=clinic_id, id=claim_id)
        if for_update:
            query = query.with_for_update()
        return query.first()

    def summary(self, clinic_id: UUID) -> dict:
        # Cancelled (void) claims are left out of every count and total.
        counts = dict(self.session.query(Claim.status, func.count(Claim.id)).filter(
            Claim.clinic_id == clinic_id, Claim.status != "void",
        ).group_by(Claim.status).all())
        total_amount = self.session.query(func.coalesce(func.sum(Claim.amount), 0)).filter(
            Claim.clinic_id == clinic_id, Claim.status != "void",
        ).scalar()
        paid_by_claim = self.session.query(
            ClaimPayment.claim_id.label("claim_id"),
            func.sum(ClaimPayment.amount).label("amount"),
        ).filter(ClaimPayment.clinic_id == clinic_id).group_by(ClaimPayment.claim_id).subquery()
        patient_collected = self.session.query(func.coalesce(func.sum(paid_by_claim.c.amount), 0)).scalar()
        patient_balance = self.session.query(func.coalesce(func.sum(func.greatest(
            Claim.patient_responsibility - func.coalesce(paid_by_claim.c.amount, 0), 0,
        )), 0)).outerjoin(paid_by_claim, paid_by_claim.c.claim_id == Claim.id).filter(
            Claim.clinic_id == clinic_id, Claim.status != "void",
        ).scalar()
        payer_paid = self.session.query(func.coalesce(func.sum(Claim.payer_paid_amount), 0)).filter_by(
            clinic_id=clinic_id,
        ).scalar()
        return {
            "claim_counts": counts,
            "total_claim_amount": total_amount,
            "payer_paid_amount": payer_paid,
            "patient_collected_amount": patient_collected,
            "patient_balance_amount": patient_balance,
        }

    def list_payments(self, clinic_id: UUID, claim_id: UUID) -> list[ClaimPayment]:
        return self.session.query(ClaimPayment).filter_by(
            clinic_id=clinic_id, claim_id=claim_id,
        ).order_by(ClaimPayment.received_at.asc(), ClaimPayment.created_at.asc()).all()

    def patient_payment_total(self, clinic_id: UUID, claim_id: UUID):
        return self.session.query(func.coalesce(func.sum(ClaimPayment.amount), 0)).filter_by(
            clinic_id=clinic_id,
            claim_id=claim_id,
        ).scalar()

    def add(self, claim: Claim) -> None:
        self.session.add(claim)
