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
def billing_dashboard(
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
def list_claims(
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
def list_claimable_visits(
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
def create_claim(
    clinic_id: UUID,
    body: ClaimCreate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    visits = VisitRepository(context.db)
    visit = visits.get(clinic_id, body.visit_id)
    if visit is None:
        raise HTTPException(status_code=404, detail="Visit was not found in this clinic.")
    if not visits.has_signed_note(clinic_id, visit.id):
        raise HTTPException(status_code=409, detail="A signed clinical note is required before billing a visit.")
    existing = context.db.query(Claim.id).filter(
        Claim.clinic_id == clinic_id, Claim.visit_id == visit.id, Claim.status != "void",
    ).first()
    if existing is not None:
        raise HTTPException(status_code=409, detail="This visit already has a claim. Open it from the claim register.")
    if body.billing_type == "self_pay":
        # The patient pays the clinic directly: the whole amount is their balance at once.
        claim = Claim(
            clinic_id=clinic_id, patient_id=visit.patient_id, visit_id=visit.id,
            billing_type="self_pay", amount=body.amount,
            patient_responsibility=body.amount, payer_paid_amount=0, adjustment_amount=0,
            diagnosis_codes=[], procedure_codes=[], status="awaiting_payment",
        )
    else:
        payer_name = (body.payer_name or "").strip()
        if not payer_name:
            raise HTTPException(status_code=422, detail="Enter the insurer or payer name for an insurance claim.")
        claim = Claim(
            clinic_id=clinic_id, patient_id=visit.patient_id, visit_id=visit.id,
            billing_type="insurance", payer_name=payer_name,
            diagnosis_codes=body.diagnosis_codes, procedure_codes=body.procedure_codes,
            amount=body.amount, status="draft",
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
        details={"source": "billing_portal", "billing_type": claim.billing_type, "staff_member_id": str(staff.id)},
    )
    context.db.commit()
    context.db.refresh(claim)
    return claim


@router.get("/claims/{claim_id}", response_model=ClaimDetailRead)
def get_claim(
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
def update_claim(
    clinic_id: UUID,
    claim_id: UUID,
    body: ClaimUpdate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    claim = ClaimRepository(context.db).get(clinic_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    values = {key: value for key, value in body.model_dump(exclude_unset=True).items() if value is not None}
    if claim.billing_type == "self_pay":
        # Only the amount applies, and only until the patient starts paying.
        if claim.status != "awaiting_payment" or ClaimRepository(context.db).patient_payment_total(clinic_id, claim.id):
            raise HTTPException(status_code=409, detail="A self-pay bill can only be changed before any payment is recorded.")
        values = {key: value for key, value in values.items() if key == "amount"}
        if values:
            claim.patient_responsibility = values["amount"]
    else:
        if claim.status not in {"draft", "rejected"}:
            raise HTTPException(status_code=409, detail="Only draft or returned insurance claims can be edited.")
        if "payer_name" in values:
            values["payer_name"] = values["payer_name"].strip()
            if not values["payer_name"]:
                raise HTTPException(status_code=422, detail="The payer name cannot be empty.")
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
def submit_claim(
    clinic_id: UUID,
    claim_id: UUID,
    body: ClaimSubmissionCreate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    """Record that the insurance claim was sent to the payer, with the payer's reference.

    There is no automatic payer integration, so this is one step: send the claim to
    the insurer, then save the reference they gave. ("queued" claims from before this
    change are accepted too.)
    """
    staff = _get_billing_staff(clinic_id, context)
    claim = ClaimRepository(context.db).get(clinic_id, claim_id, for_update=True)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.billing_type != "insurance":
        raise HTTPException(status_code=409, detail="Self-pay bills are not submitted to a payer.")
    if claim.status not in {"draft", "rejected", "queued"}:
        raise HTTPException(status_code=409, detail="This claim has already been submitted.")
    if claim.amount is None or claim.amount <= 0:
        raise HTTPException(status_code=409, detail="Enter a claim amount greater than zero before submitting it.")
    if not (claim.payer_name or "").strip():
        raise HTTPException(status_code=409, detail="Enter the payer name before submitting the claim.")
    if claim.visit_id is None or not VisitRepository(context.db).has_signed_note(clinic_id, claim.visit_id):
        raise HTTPException(status_code=409, detail="A signed clinical note is required before submitting a claim.")
    payer_claim_id = body.payer_claim_id.strip()
    if not payer_claim_id:
        raise HTTPException(status_code=422, detail="Enter the payer's submission reference.")
    claim.payer_claim_id = payer_claim_id
    claim.submitted_at = datetime.now(timezone.utc)
    claim.rejection_reason = None
    claim.status = "submitted"
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, patient_id=claim.patient_id,
        action="claim.submitted", resource_type="claim", resource_id=str(claim.id),
        details={"payer_claim_id": payer_claim_id, "staff_member_id": str(staff.id)},
    )
    context.db.commit()
    context.db.refresh(claim)
    return claim


@router.post("/claims/{claim_id}/cancel", response_model=ClaimRead)
def cancel_claim(
    clinic_id: UUID,
    claim_id: UUID,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    """Cancel a claim created by mistake. Only before it is submitted or paid; the visit
    can then be billed again."""
    staff = _get_billing_staff(clinic_id, context)
    repository = ClaimRepository(context.db)
    claim = repository.get(clinic_id, claim_id, for_update=True)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.status not in {"draft", "rejected", "queued", "awaiting_payment"}:
        raise HTTPException(status_code=409, detail="Only unsent claims or unpaid self-pay bills can be cancelled.")
    if repository.patient_payment_total(clinic_id, claim.id):
        raise HTTPException(status_code=409, detail="This bill already has payments and cannot be cancelled.")
    claim.status = "void"
    AuditEventRepository(context.db).record(
        clinic_id=clinic_id, actor_user_id=context.user.id, patient_id=claim.patient_id,
        action="claim.cancelled", resource_type="claim", resource_id=str(claim.id),
        details={"staff_member_id": str(staff.id)},
    )
    context.db.commit()
    context.db.refresh(claim)
    return claim


@router.post("/claims/{claim_id}/reject", response_model=ClaimRead)
def reject_claim(
    clinic_id: UUID,
    claim_id: UUID,
    body: ClaimRejectionCreate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    claim = ClaimRepository(context.db).get(clinic_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.billing_type != "insurance" or claim.status not in {"queued", "submitted"}:
        raise HTTPException(status_code=409, detail="Only submitted insurance claims can be returned.")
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
def adjudicate_claim(
    clinic_id: UUID,
    claim_id: UUID,
    body: ClaimAdjudicationCreate,
    context: AuthContext = Depends(require_clinic_role("billing_staff")),
):
    staff = _get_billing_staff(clinic_id, context)
    claim = ClaimRepository(context.db).get(clinic_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found in this clinic.")
    if claim.billing_type != "insurance" or claim.status != "submitted":
        raise HTTPException(status_code=409, detail="Only submitted insurance claims can get a payer decision.")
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
def record_patient_claim_payment(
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
    if claim.status not in {"awaiting_payment", "adjudicated", "partially_paid", "denied"}:
        raise HTTPException(
            status_code=409,
            detail="Record patient payments on a self-pay bill, or after the payer's decision on an insurance claim.",
        )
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
