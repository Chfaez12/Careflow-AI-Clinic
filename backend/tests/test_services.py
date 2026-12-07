from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.services.draft_dedupe import merge_lab_orders, merge_prescriptions, name_keys
from app.services.note_text import strip_ai_review_text
from app.services.subscription_access import effective_status, is_manual_trial, subscription_grants_access


# ---------------------------------------------------------------- AI draft de-duplication

def test_brand_and_generic_names_are_one_medicine():
    assert name_keys("Panadol") & name_keys("Paracetamol 500 mg tablets")
    assert name_keys("Paracetamol (Panadol)") & name_keys("panadol")


def test_combination_brand_stays_separate():
    assert not (name_keys("Panadol Extra") & name_keys("Paracetamol"))


def test_merge_prescriptions_fills_missing_details():
    merged = merge_prescriptions([
        {"medication_name": "Paracetamol", "dose": None, "frequency": "TDS"},
        {"medication_name": "Panadol 500mg", "dose": "500 mg", "frequency": None},
        {"medication_name": "Amoxicillin", "dose": "250 mg"},
    ])
    assert len(merged) == 2
    paracetamol = merged[0]
    assert paracetamol["dose"] == "500 mg" and paracetamol["frequency"] == "TDS"


def test_merge_lab_orders_drops_repeats():
    merged = merge_lab_orders([{"test_name": "CBC"}, {"test_name": "cbc"}, {"test_name": "Lipid profile"}])
    assert [item["test_name"] for item in merged] == ["CBC", "Lipid profile"]


def test_blank_names_never_merge():
    assert len(merge_prescriptions([{"medication_name": ""}, {"medication_name": None}])) == 2


# ---------------------------------------------------------------- signed note text

def test_review_banner_and_not_stated_remarks_are_removed():
    draft = ("DRAFT — AI-generated; requires clinician review and signature.\n\n"
             "Plan: Paracetamol (dose, route, and frequency not stated). Rest.")
    assert strip_ai_review_text(draft) == "Plan: Paracetamol. Rest."


def test_plain_text_is_untouched():
    assert strip_ai_review_text("Plan: rest and fluids.") == "Plan: rest and fluids."
    assert strip_ai_review_text(None) == ""


# ---------------------------------------------------------------- subscription access

def sub(status, stripe_id=None, end=None):
    return SimpleNamespace(status=status, stripe_subscription_id=stripe_id, current_period_end=end)


def test_no_subscription_blocks_access():
    assert not subscription_grants_access(None)


def test_stripe_statuses():
    assert subscription_grants_access(sub("active", "sub_1"))
    assert subscription_grants_access(sub("trialing", "sub_1"))
    assert not subscription_grants_access(sub("past_due", "sub_1"))
    assert not subscription_grants_access(sub("canceled", "sub_1"))


def test_manual_trial_expires_on_its_end_date():
    now = datetime.now(timezone.utc)
    running = sub("trialing", end=now + timedelta(days=3))
    ended = sub("trialing", end=now - timedelta(minutes=1))
    assert is_manual_trial(running) and subscription_grants_access(running)
    assert effective_status(ended) == "trial_expired" and not subscription_grants_access(ended)
    assert effective_status(sub("trialing")) == "trial_expired"  # no end date is not an endless trial
