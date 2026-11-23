"""Billing staff claim dashboard and claim-preparation APIs."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.dependencies.auth import AuthContext, require_clinic_role
from app.models.claim import Claim
from app.models.claim_payment import ClaimPayment
from app.models.outbox_event import OutboxEvent
from app.repositories.audit_events import AuditEventRepository
from app.repositories.claims import ClaimRepository
from app.repositories.patients import PatientRepository
from app.repositories.staff_members import StaffMemberRepository
from app.repositories.visits import VisitRepository
from app.schemas.billing_portal import (
    ClaimAdjudicationCreate,
    ClaimCreate,
    ClaimDetailRead,
    ClaimList,
    ClaimListItem,
    ClaimPaymentCreate,
    ClaimPaymentRead,
    ClaimRead,
    ClaimRejectionCreate,
    ClaimSubmissionCreate,
    ClaimUpdate,
)
from app.services.notification_service import clinic_members, notify_users, patient_user


router = APIRouter(prefix="/auth/clinics/{clinic_id}/billing", tags=["Billing Portal"])


def _get_billing_staff(clinic_id: UUID, context: AuthContext):
    staff = StaffMemberRepository(context.db).get_for_user(clinic_id, context.user.id)
    if staff is None or not staff.is_active or staff.role != "billing_staff":
        raise HTTPException(status_code=403, detail="An active billing staff profile is required.")
    return staff


def _claim_list_item(claim: Claim, patient) -> dict:
    return {**ClaimRead.model_validate(claim).model_dump(), "patient_name": f"{patient.first_name} {patient.last_name}"}


def _claim_detail(repository: ClaimRepository, claim: Claim, patient) -> dict:
    payments = repository.list_payments(claim.clinic_id, claim.id)
    patient_paid = sum((Decimal(str(payment.amount)) for payment in payments), Decimal("0"))
    balance = max(Decimal(str(claim.patient_responsibility or 0)) - patient_paid, Decimal("0"))
    return {
        **ClaimRead.model_validate(claim).model_dump(),
        "patient_name": f"{patient.first_name} {patient.last_name}",
        "patient_paid_amount": patient_paid,
        "patient_balance": balance,
        "payments": [ClaimPaymentRead.model_validate(payment).model_dump() for payment in payments],
    }


@router.get("/dashboard")
async def billing_dashboard(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    summary = ClaimRepository(context.db).summary(clinic_id)
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id,
        actor_user_id=context.user.id,
        action="billing.dashboard.read",
        resource_type="billing_dashboard",
        details={"source": "billing_portal", "staff_member_id": str(staff.id)},
    )
    context.db.commit()
    return {"staff_member_id": staff.id, **summary}


@router.get("/claims", response_model=ClaimList)
async def list_claims(
    clinic_id: UUID,
    claim_status: str | None = Query(default=None, alias="status", max_length=30),
    search: str | None = Query(default=None, max_length=150),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    rows = ClaimRepository(context.db).list_for_clinic(
        clinic_id,
        status=claim_status,
        search=search,
        limit=limit + 1,
        offset=offset,
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    for claim, _ in rows:
        AuditEventRepository(context.db).record(
            clinic_id=clinic_id,
            actor_user_id=context.user.id,
            patient_id=claim.patient_id,
            action="claim.read_by_billing",
            resource_type="claim",
            resource_id=str(claim.id),
            details={"source": "billing_portal", "staff_member_id": str(staff.id)},
        )
    context.db.commit()
    return {
        "items": [_claim_list_item(claim, patient) for claim, patient in rows],
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
    }


@router.get("/eligible-visits")
async def list_claimable_visits(
    clinic_id: UUID,
    search: str | None = Query(default=None, max_length=150),
    limit: int = Query(default=100, ge=1, le=200),
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    """Return clinic visits with a signed note that do not already have an active claim."""
    staff = _get_billing_staff(clinic_id, context)
    rows = VisitRepository(context.db).list_billable(clinic_id, search=search, limit=limit)
    for visit, patient in rows:
        AuditEventRepository(context.db).record(
            clinic_id=clinic_id,
            actor_user_id=context.user.id,
            patient_id=patient.id,
            action="billing.eligible_visit.read",
            resource_type="visit",
            resource_id=str(visit.id),
            details={"staff_member_id": str(staff.id)},
        )
    context.db.commit()
    return [{
        "visit_id": visit.id,
        "patient_id": patient.id,
        "patient_name": f"{patient.first_name} {patient.last_name}",
        "started_at": visit.started_at,
        "status": visit.status,
        "chief_complaint": visit.chief_complaint,
    } for visit, patient in rows]


@router.post("/claims", response_model=ClaimRead, status_code=status.HTTP_201_CREATED)
async def create_claim(
    clinic_id: UUID,
    body: ClaimCreate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    visits = VisitRepository(context.db)
    visit = visits.get(clinic_id, body.visit_id)
    if visit is None or visit.patient_id != body.patient_id:
        raise HTTPException(status_code=404, detail="Visit was not found for this patient in the clinic.")
    if not visits.has_signed_note(clinic_id, visit.id):
        raise HTTPException(status_code=409, detail="A signed clinical note is required before drafting a claim.")
    claim = Claim(
        clinic_id=clinic_id,
        patient_id=body.patient_id,
        visit_id=visit.id,
        payer_name=body.payer_name,
        diagnosis_codes=body.diagnosis_codes,
        procedure_codes=body.procedure_codes,
        amount=body.amount,
        status="draft",
    )
    ClaimRepository(context.db).add(claim)
    context.db.flush()
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id,
        actor_user_id=context.user.id,
        patient_id=claim.patient_id,
        action="claim.created_by_billing",
        resource_type="claim",
        resource_id=str(claim.id),
        details={"source": "billing_portal", "staff_member_id": str(staff.id)},
    )
    context.db.commit()
    context.db.refresh(claim)
    return claim


@router.get("/claims/{claim_id}", response_model=ClaimDetailRead)
async def get_claim(
    clinic_id: UUID,
    claim_id: UUID,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    claim = ClaimRepository(context.db).get(clinic_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    repository = ClaimRepository(context.db)
    patient = PatientRepository(context.db).get_in_clinic(clinic_id, claim.patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Claim patient was not found in this clinic.")
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id,
        actor_user_id=context.user.id,
        patient_id=claim.patient_id,
        action="claim.read_by_billing",
        resource_type="claim",
        resource_id=str(claim.id),
        details={"source": "billing_portal", "staff_member_id": str(staff.id)},
    )
    context.db.commit()
    return _claim_detail(repository, claim, patient)


@router.patch("/claims/{claim_id}", response_model=ClaimRead)
async def update_claim(
    clinic_id: UUID,
    claim_id: UUID,
    body: ClaimUpdate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    claim = ClaimRepository(context.db).get(clinic_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.status not in {"draft", "rejected"}:
        raise HTTPException(status_code=409, detail="Only draft or rejected claims can be edited.")
    values = body.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=422, detail="Provide at least one claim field to update.")
    for key, value in values.items():
        setattr(claim, key, value)
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id,
        actor_user_id=context.user.id,
        patient_id=claim.patient_id,
        action="claim.updated_by_billing",
        resource_type="claim",
        resource_id=str(claim.id),
        details={"source": "billing_portal", "fields": sorted(values), "staff_member_id": str(staff.id)},
    )
    context.db.commit()
    context.db.refresh(claim)
    return claim


@router.post("/claims/{claim_id}/submit", response_model=ClaimRead)
async def submit_claim(
    clinic_id: UUID,
    claim_id: UUID,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    repository = ClaimRepository(context.db)
    claim = repository.get(clinic_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.status not in {"draft", "rejected"}:
        raise HTTPException(status_code=409, detail="This claim has already been queued or submitted.")
    if claim.amount is None or claim.amount <= 0:
        raise HTTPException(status_code=409, detail="Enter a claim amount greater than zero before queuing it.")
    if claim.visit_id is None or not VisitRepository(context.db).has_signed_note(clinic_id, claim.visit_id):
        raise HTTPException(status_code=409, detail="A signed clinical note is required before submitting a claim.")
    claim.status = "queued"
    claim.rejection_reason = None
    context.db.add(OutboxEvent(
        clinic_id=clinic_id,
        event_type="claim.submission.requested",
        aggregate_type="claim",
        aggregate_id=str(claim.id),
        payload={"claim_id": str(claim.id), "patient_id": str(claim.patient_id)},
    ))
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id,
        actor_user_id=context.user.id,
        patient_id=claim.patient_id,
        action="claim.queued_for_submission",
        resource_type="claim",
        resource_id=str(claim.id),
        details={"source": "billing_portal", "staff_member_id": str(staff.id)},
    )
    context.db.commit()
    context.db.refresh(claim)
    return claim


@router.post("/claims/{claim_id}/mark-submitted", response_model=ClaimRead)
async def mark_claim_submitted(
    clinic_id: UUID,
    claim_id: UUID,
    body: ClaimSubmissionCreate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    claim = ClaimRepository(context.db).get(clinic_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.status != "queued":
        raise HTTPException(status_code=409, detail="Only queued claims can be marked as submitted.")
    payer_claim_id = body.payer_claim_id.strip()
    if not payer_claim_id:
        raise HTTPException(status_code=422, detail="Enter the payer's submission reference.")
    claim.payer_claim_id = payer_claim_id
    claim.submitted_at = datetime.now(timezone.utc)
    claim.status = "submitted"
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, patient_id=claim.patient_id,
        action="claim.marked_submitted", resource_type="claim", resource_id=str(claim.id),
        details={"payer_claim_id": payer_claim_id, "staff_member_id": str(staff.id)},
    )
    context.db.commit()
    context.db.refresh(claim)
    return claim


@router.post("/claims/{claim_id}/reject", response_model=ClaimRead)
async def reject_claim(
    clinic_id: UUID,
    claim_id: UUID,
    body: ClaimRejectionCreate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    claim = ClaimRepository(context.db).get(clinic_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.status not in {"queued", "submitted"}:
        raise HTTPException(status_code=409, detail="Only queued or submitted claims can be rejected.")
    claim.status = "rejected"
    claim.rejection_reason = body.reason.strip()
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, patient_id=claim.patient_id,
        action="claim.rejected", resource_type="claim", resource_id=str(claim.id),
        details={"staff_member_id": str(staff.id)},
    )
    context.db.commit()
    context.db.refresh(claim)
    return claim


@router.post("/claims/{claim_id}/adjudicate", response_model=ClaimRead)
async def adjudicate_claim(
    clinic_id: UUID,
    claim_id: UUID,
    body: ClaimAdjudicationCreate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    claim = ClaimRepository(context.db).get(clinic_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.status != "submitted":
        raise HTTPException(status_code=409, detail="Only submitted claims can be adjudicated.")
    if claim.amount is None:
        raise HTTPException(status_code=409, detail="Add the claim amount before recording the payer's decision.")
    allocation = body.payer_paid_amount + body.patient_responsibility + body.adjustment_amount
    if allocation != Decimal(str(claim.amount)):
        raise HTTPException(
            status_code=422,
            detail="Payer payment, patient responsibility, and adjustments must add up to the claim amount.",
        )
    claim.payer_paid_amount = body.payer_paid_amount
    claim.patient_responsibility = body.patient_responsibility
    claim.adjustment_amount = body.adjustment_amount
    claim.denial_reason = body.denial_reason.strip() if body.denial_reason else None
    claim.adjudicated_at = datetime.now(timezone.utc)
    if claim.denial_reason and body.payer_paid_amount == 0:
        claim.status = "denied"
    elif body.patient_responsibility == 0:
        claim.status = "paid"
    else:
        claim.status = "adjudicated"
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, patient_id=claim.patient_id,
        action="claim.adjudicated", resource_type="claim", resource_id=str(claim.id),
        details={
            "payer_paid_amount": str(body.payer_paid_amount),
            "patient_responsibility": str(body.patient_responsibility),
            "adjustment_amount": str(body.adjustment_amount),
            "staff_member_id": str(staff.id),
        },
    )
    context.db.commit()
    context.db.refresh(claim)
    return claim


@router.post("/claims/{claim_id}/payments", response_model=ClaimPaymentRead, status_code=status.HTTP_201_CREATED)
async def record_patient_claim_payment(
    clinic_id: UUID,
    claim_id: UUID,
    body: ClaimPaymentCreate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    repository = ClaimRepository(context.db)
    claim = repository.get(clinic_id, claim_id, for_update=True)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.status not in {"adjudicated", "partially_paid", "denied"}:
        raise HTTPException(status_code=409, detail="Record patient payments after the payer's decision is recorded.")
    received_at = body.received_at or datetime.now(timezone.utc)
    if received_at.tzinfo is None or received_at.utcoffset() is None:
        raise HTTPException(status_code=422, detail="received_at must include a timezone offset.")
    already_paid = Decimal(str(repository.patient_payment_total(clinic_id, claim.id) or 0))
    remaining = max(Decimal(str(claim.patient_responsibility)) - already_paid, Decimal("0"))
    if body.amount > remaining:
        raise HTTPException(status_code=422, detail=f"Payment exceeds the remaining patient balance of {remaining} PKR.")
    payment = ClaimPayment(
        clinic_id=clinic_id,
        claim_id=claim.id,
        received_by_staff_id=staff.id,
        amount=body.amount,
        payment_method=body.payment_method,
        reference=body.reference.strip() if body.reference else None,
        notes=body.notes.strip() if body.notes else None,
        received_at=received_at,
    )
    context.db.add(payment)
    context.db.flush()
    total_paid = already_paid + body.amount
    if total_paid >= Decimal(str(claim.patient_responsibility)):
        claim.status = "paid"
    else:
        claim.status = "partially_paid"
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, patient_id=claim.patient_id,
        action="claim.patient_payment_recorded", resource_type="claim_payment",
        resource_id=str(payment.id),
        details={"claim_id": str(claim.id), "amount": str(body.amount), "staff_member_id": str(staff.id)},
    )
    context.db.add(OutboxEvent(
        clinic_id=clinic_id,
        event_type="claim.patient_payment.recorded",
        aggregate_type="claim",
        aggregate_id=str(claim.id),
        payload={"claim_id": str(claim.id), "payment_id": str(payment.id), "amount": str(body.amount)},
    ))
    admin_user_ids = clinic_members(context.db, clinic_id, ("clinic_admin", "billing_staff"))
    patient_user_id = patient_user(context.db, clinic_id, claim.patient_id)
    payment_notice = f"A patient payment of PKR {body.amount:.2f} was recorded on this claim."
    notify_users(
        context.db, clinic_id=clinic_id, recipient_user_ids=admin_user_ids,
        actor_user_id=context.user.id, event_type="billing.patient_payment.recorded",
        title="Claim payment recorded", body=payment_notice,
        resource_type="claim", resource_id=claim.id, target_page="Overview",
    )
    if patient_user_id:
        notify_users(
            context.db, clinic_id=clinic_id, recipient_user_ids=[patient_user_id],
            actor_user_id=context.user.id, event_type="billing.patient_payment.recorded",
            title="Payment recorded", body=payment_notice,
            resource_type="claim", resource_id=claim.id, target_page="Health records",
        )
    context.db.commit()
    context.db.refresh(payment)
    return payment
