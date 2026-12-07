from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.services.revenue_report import ClaimRow, PaymentRow, build_revenue_report, months_between

UTC = timezone.utc
OCT1 = datetime(2026, 10, 1, tzinfo=UTC)
DEC1 = datetime(2026, 12, 1, tzinfo=UTC)
DOCTOR = uuid4()


def claim(status="paid", billing_type="self_pay", amount="100", payer_paid="0", patient="100",
          created=datetime(2026, 10, 5, tzinfo=UTC), adjudicated=None, visit=True, doctor=DOCTOR):
    return ClaimRow(id=uuid4(), status=status, billing_type=billing_type, amount=Decimal(amount),
                    payer_paid_amount=Decimal(payer_paid), patient_responsibility=Decimal(patient),
                    created_at=created, adjudicated_at=adjudicated, visit_id=uuid4() if visit else None,
                    doctor_id=doctor, doctor_name="Dr Ayesha" if doctor else None)


def report(claims, payments, start=OCT1, end=DEC1, zone=None):
    return build_revenue_report(claims, payments, period_start=start, period_end=end, zone=zone)


def test_self_pay_bill_paid_in_full():
    bill = claim()
    result = report([bill], [PaymentRow(bill.id, Decimal("100"), datetime(2026, 10, 6, tzinfo=UTC))])
    totals = result["totals"]
    assert totals["billed"] == Decimal("100.00")
    assert totals["collected"] == Decimal("100.00")
    assert totals["outstanding"] == Decimal("0")
    assert totals["collection_rate"] == 1.0
    assert totals["collected_per_visit"] == Decimal("100.00")


def test_insurance_claim_counts_payer_and_patient_shares():
    insured = claim(status="partially_paid", billing_type="insurance", amount="300", payer_paid="200",
                    patient="50", created=datetime(2026, 11, 2, tzinfo=UTC),
                    adjudicated=datetime(2026, 11, 20, tzinfo=UTC))
    result = report([insured], [PaymentRow(insured.id, Decimal("20"), datetime(2026, 11, 21, tzinfo=UTC))])
    totals = result["totals"]
    assert totals["collected_from_payers"] == Decimal("200.00")
    assert totals["collected_from_patients"] == Decimal("20.00")
    assert totals["collected"] == Decimal("220.00")
    assert totals["outstanding_patient_balance"] == Decimal("30.00")


def test_void_claims_are_ignored_everywhere():
    result = report([claim(status="void", amount="999", patient="999")], [])
    assert result["totals"]["billed"] == 0
    assert result["totals"]["claims"] == 0
    assert result["totals"]["outstanding"] == 0


def test_rejected_claims_counted_but_not_owed():
    result = report([claim(status="rejected", billing_type="insurance", amount="80", patient="80"), claim()], [])
    totals = result["totals"]
    assert totals["rejected_claims"] == 1
    assert totals["rejected_amount"] == Decimal("80.00")
    assert totals["rejection_rate"] == 0.5
    assert totals["outstanding_patient_balance"] == Decimal("100.00")  # only the open self-pay bill


def test_claims_waiting_on_insurer_are_outstanding_even_if_older():
    waiting = claim(status="submitted", billing_type="insurance", amount="40", patient="0",
                    created=datetime(2026, 9, 3, tzinfo=UTC))
    result = report([waiting], [])
    assert result["totals"]["billed"] == 0  # created before the period
    assert result["totals"]["outstanding_with_payers"] == Decimal("40.00")


def test_payments_outside_the_period_are_not_collected_but_reduce_balance():
    bill = claim()
    result = report([bill], [PaymentRow(bill.id, Decimal("100"), datetime(2026, 9, 30, tzinfo=UTC))])
    assert result["totals"]["collected"] == 0
    assert result["totals"]["outstanding"] == 0


def test_monthly_buckets_cover_period_and_respect_exclusive_end():
    result = report([claim(created=datetime(2026, 11, 30, 23, tzinfo=UTC))], [])
    assert [row["month"] for row in result["by_month"]] == ["2026-10", "2026-11"]
    assert result["by_month"][1]["billed"] == Decimal("100.00")


def test_monthly_buckets_use_clinic_time_zone():
    karachi = ZoneInfo("Asia/Karachi")
    # 20:00 UTC on 31 Oct is 01:00 on 1 Nov in Karachi.
    late = claim(created=datetime(2026, 10, 31, 20, tzinfo=UTC))
    start = datetime(2026, 10, 1, tzinfo=karachi)
    end = datetime(2026, 12, 1, tzinfo=karachi)
    result = report([late], [], start=start, end=end, zone=karachi)
    by_month = {row["month"]: row["billed"] for row in result["by_month"]}
    assert by_month["2026-11"] == Decimal("100.00")
    assert by_month["2026-10"] == 0


def test_by_doctor_groups_unassigned_claims_separately():
    result = report([claim(), claim(doctor=None, visit=False, amount="50", patient="50")], [])
    names = {row["doctor_name"]: row for row in result["by_doctor"]}
    assert names["Dr Ayesha"]["billed"] == Decimal("100.00")
    assert names["Dr Ayesha"]["visits"] == 1
    assert names["No doctor recorded"]["billed"] == Decimal("50.00")


def test_empty_period_has_no_division_errors():
    result = report([], [])
    assert result["totals"]["collection_rate"] == 0.0
    assert result["totals"]["rejection_rate"] == 0.0
    assert result["totals"]["collected_per_visit"] == 0


def test_months_between_crosses_year_end():
    from datetime import date
    assert months_between(date(2026, 11, 15), date(2027, 2, 1)) == ["2026-11", "2026-12", "2027-01", "2027-02"]
