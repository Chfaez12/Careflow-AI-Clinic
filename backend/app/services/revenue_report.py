"""Clinic revenue report for the clinic admin (owner) dashboard.

The database queries live in ``app.api.clinic_reports``; this module only turns
the fetched rows into totals, so the arithmetic can be unit tested without a
database.

Definitions (all in the clinic's currency, cancelled/void claims excluded):

* billed       -- amount of claims created in the period
* collected    -- patient payments received in the period, plus what payers
                  paid on claims adjudicated in the period
* outstanding  -- money still expected today: unpaid patient balances, plus
                  insurance claims sent to a payer and not yet decided
* rejected     -- claims created in the period that a payer rejected or denied
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

ZERO = Decimal("0")
REJECTED_STATUSES = {"rejected", "denied"}
WITH_PAYER_STATUSES = {"submitted"}


@dataclass(frozen=True)
class ClaimRow:
    id: UUID
    status: str
    billing_type: str
    amount: Decimal
    payer_paid_amount: Decimal
    patient_responsibility: Decimal
    created_at: datetime
    adjudicated_at: datetime | None
    visit_id: UUID | None
    doctor_id: UUID | None
    doctor_name: str | None


@dataclass(frozen=True)
class PaymentRow:
    claim_id: UUID
    amount: Decimal
    received_at: datetime


def money(value) -> Decimal:
    if value is None:
        return ZERO
    return Decimal(str(value)).quantize(Decimal("0.01"))


def month_key(moment: datetime | date) -> str:
    return f"{moment.year:04d}-{moment.month:02d}"


def months_between(start: date, end: date) -> list[str]:
    """Every month from start to end inclusive, as YYYY-MM keys."""
    keys, year, month = [], start.year, start.month
    while (year, month) <= (end.year, end.month):
        keys.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return keys


def _in_period(moment: datetime | None, start: datetime, end: datetime) -> bool:
    return moment is not None and start <= moment < end


def build_revenue_report(
    claims: list[ClaimRow],
    payments: list[PaymentRow],
    *,
    period_start: datetime,
    period_end: datetime,
    zone=None,
) -> dict:
    """Summarize claims and payments for ``[period_start, period_end)``.

    ``claims`` must hold every non-void claim the report may touch (claims
    created in the period, claims adjudicated in the period and claims with
    open balances). ``payments`` must hold every patient payment for those
    claims; payments outside the period still count toward open balances.
    ``zone`` converts timestamps to the clinic's local time for monthly buckets.
    """
    local = (lambda moment: moment.astimezone(zone)) if zone else (lambda moment: moment)
    claims = [claim for claim in claims if claim.status != "void"]
    by_id = {claim.id: claim for claim in claims}

    paid_by_claim: dict[UUID, Decimal] = {}
    for payment in payments:
        if payment.claim_id in by_id:
            paid_by_claim[payment.claim_id] = paid_by_claim.get(payment.claim_id, ZERO) + money(payment.amount)

    # The end is exclusive, so the last month is the one holding the last instant before it.
    last_moment = max(period_start, period_end - timedelta(microseconds=1))
    months = months_between(local(period_start).date(), local(last_moment).date())
    monthly = {key: {"month": key, "billed": ZERO, "collected": ZERO} for key in months}

    doctors: dict[str, dict] = {}

    def doctor_bucket(claim: ClaimRow) -> dict:
        key = str(claim.doctor_id) if claim.doctor_id else "unassigned"
        if key not in doctors:
            doctors[key] = {
                "doctor_id": claim.doctor_id,
                "doctor_name": claim.doctor_name or "No doctor recorded",
                "billed": ZERO, "collected": ZERO, "claims": 0, "visits": set(),
            }
        return doctors[key]

    totals = {"billed": ZERO, "collected": ZERO, "collected_from_patients": ZERO,
              "collected_from_payers": ZERO, "rejected_amount": ZERO}
    by_type = {"self_pay": ZERO, "insurance": ZERO}
    counts = {"claims": 0, "rejected": 0, "visits": set()}

    for claim in claims:
        if _in_period(claim.created_at, period_start, period_end):
            amount = money(claim.amount)
            totals["billed"] += amount
            counts["claims"] += 1
            if claim.visit_id:
                counts["visits"].add(claim.visit_id)
            bucket = monthly.get(month_key(local(claim.created_at)))
            if bucket:
                bucket["billed"] += amount
            doctor = doctor_bucket(claim)
            doctor["billed"] += amount
            doctor["claims"] += 1
            if claim.visit_id:
                doctor["visits"].add(claim.visit_id)
            if claim.status in REJECTED_STATUSES:
                counts["rejected"] += 1
                totals["rejected_amount"] += amount
        if claim.billing_type == "insurance" and _in_period(claim.adjudicated_at, period_start, period_end):
            paid = money(claim.payer_paid_amount)
            if paid:
                totals["collected"] += paid
                totals["collected_from_payers"] += paid
                by_type["insurance"] += paid
                bucket = monthly.get(month_key(local(claim.adjudicated_at)))
                if bucket:
                    bucket["collected"] += paid
                doctor_bucket(claim)["collected"] += paid

    for payment in payments:
        claim = by_id.get(payment.claim_id)
        if claim is None or not _in_period(payment.received_at, period_start, period_end):
            continue
        amount = money(payment.amount)
        totals["collected"] += amount
        totals["collected_from_patients"] += amount
        by_type["self_pay" if claim.billing_type == "self_pay" else "insurance"] += amount
        bucket = monthly.get(month_key(local(payment.received_at)))
        if bucket:
            bucket["collected"] += amount
        doctor_bucket(claim)["collected"] += amount

    patient_balance = ZERO
    with_payer = ZERO
    for claim in claims:
        if claim.status in REJECTED_STATUSES:
            continue
        balance = money(claim.patient_responsibility) - paid_by_claim.get(claim.id, ZERO)
        if balance > 0:
            patient_balance += balance
        if claim.billing_type == "insurance" and claim.status in WITH_PAYER_STATUSES:
            with_payer += money(claim.amount)

    visits = len(counts["visits"])
    doctor_rows = sorted(
        ({**row, "visits": len(row["visits"])} for row in doctors.values()),
        key=lambda row: (-row["collected"], -row["billed"], row["doctor_name"]),
    )
    return {
        "period": {"start": period_start, "end": period_end},
        "totals": {
            **totals,
            "outstanding": patient_balance + with_payer,
            "outstanding_patient_balance": patient_balance,
            "outstanding_with_payers": with_payer,
            "claims": counts["claims"],
            "rejected_claims": counts["rejected"],
            "rejection_rate": round(counts["rejected"] / counts["claims"], 4) if counts["claims"] else 0.0,
            "billed_visits": visits,
            "collected_per_visit": (totals["collected"] / visits).quantize(Decimal("0.01")) if visits else ZERO,
            "collection_rate": round(float(totals["collected"] / totals["billed"]), 4) if totals["billed"] else 0.0,
        },
        "by_month": list(monthly.values()),
        "by_doctor": doctor_rows,
        "by_billing_type": [{"billing_type": key, "collected": value} for key, value in by_type.items()],
    }
