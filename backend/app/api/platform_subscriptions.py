"""Platform-owner subscription and billing oversight APIs."""

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.config import settings
from app.dependencies.auth import AuthContext, require_platform_admin
from app.repositories.platform_subscriptions import PlatformSubscriptionRepository


router = APIRouter(prefix="/auth/platform", tags=["Platform Subscription Administration"])


def _subscription_read(subscription, clinic) -> dict:
    return {
        "clinic_id": clinic.id,
        "clinic_name": clinic.name,
        "clinic_slug": clinic.slug,
        "clinic_email": clinic.email,
        "clinic_is_active": clinic.is_active,
        "clinic_deleted_at": clinic.deleted_at,
        "subscription_id": subscription.id if subscription else None,
        "plan_interval": subscription.plan_interval if subscription else None,
        "price_id": subscription.price_id if subscription else None,
        "status": subscription.status if subscription else "not_subscribed",
        "current_period_end": subscription.current_period_end if subscription else None,
        "cancel_at_period_end": subscription.cancel_at_period_end if subscription else False,
        "updated_at": subscription.updated_at if subscription else None,
        "has_stripe_customer": bool(subscription and subscription.stripe_customer_id),
    }


async def _stripe_price(price_id: str | None) -> dict | None:
    if not price_id or not settings.stripe_secret_key:
        return None
    async with httpx.AsyncClient(timeout=12) as client:
        response = await client.get(
            f"https://api.stripe.com/v1/prices/{price_id}",
            auth=(settings.stripe_secret_key.get_secret_value(), ""),
        )
    if response.is_error:
        return None
    data = response.json()
    return {"id": data.get("id"), "unit_amount": data.get("unit_amount"), "currency": data.get("currency")}


@router.get("/overview")
async def platform_overview(context: AuthContext = Depends(require_platform_admin)):
    repository = PlatformSubscriptionRepository(context.db)
    summary = repository.summary()
    billable = repository.billable_subscriptions()
    configured_prices = {
        "month": await _stripe_price(settings.stripe_price_monthly_id),
        "year": await _stripe_price(settings.stripe_price_yearly_id),
    }
    mrr = defaultdict(Decimal)
    arr = defaultdict(Decimal)
    for subscription in billable:
        price = configured_prices.get(subscription.plan_interval or "")
        if not price or price.get("unit_amount") is None or not price.get("currency"):
            continue
        currency = price["currency"].upper()
        amount = Decimal(price["unit_amount"]) / Decimal(100)
        if subscription.plan_interval == "month":
            mrr[currency] += amount
            arr[currency] += amount * 12
        elif subscription.plan_interval == "year":
            mrr[currency] += amount / 12
            arr[currency] += amount
    summary["active_subscription_count"] = sum(
        summary["status_counts"].get(value, 0) for value in ("active", "trialing")
    )
    summary["mrr_by_currency"] = [
        {"currency": currency, "amount": round(float(amount), 2)}
        for currency, amount in sorted(mrr.items())
    ]
    summary["arr_by_currency"] = [
        {"currency": currency, "amount": round(float(amount), 2)}
        for currency, amount in sorted(arr.items())
    ]
    summary["billing_metrics_available"] = bool(configured_prices["month"] or configured_prices["year"])
    return summary


@router.get("/subscriptions")
async def list_platform_subscriptions(
    search: str | None = Query(default=None, max_length=150),
    status_filter: str | None = Query(default=None, alias="status", max_length=40),
    interval: Literal["month", "year"] | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: AuthContext = Depends(require_platform_admin),
):
    rows, total = PlatformSubscriptionRepository(context.db).list_subscriptions(
        search=search,
        status=status_filter,
        interval=interval,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [_subscription_read(subscription, clinic) for subscription, clinic in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/clinics/{clinic_id}/subscription")
async def get_platform_clinic_subscription(
    clinic_id: UUID,
    context: AuthContext = Depends(require_platform_admin),
):
    subscription, clinic = PlatformSubscriptionRepository(context.db).get_for_clinic(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    return _subscription_read(subscription, clinic)


@router.get("/clinics/{clinic_id}/subscription/invoices")
async def list_platform_clinic_invoices(
    clinic_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    context: AuthContext = Depends(require_platform_admin),
):
    subscription, clinic = PlatformSubscriptionRepository(context.db).get_for_clinic(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    if not subscription or not subscription.stripe_customer_id:
        return {"items": []}
    if not settings.stripe_secret_key:
        raise HTTPException(status_code=503, detail="Stripe is not configured on the server.")
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            "https://api.stripe.com/v1/invoices",
            params={"customer": subscription.stripe_customer_id, "limit": limit},
            auth=(settings.stripe_secret_key.get_secret_value(), ""),
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail="Could not retrieve this clinic’s invoices from Stripe.")
    return {"items": [{
        "id": invoice.get("id"),
        "number": invoice.get("number"),
        "status": invoice.get("status"),
        "currency": invoice.get("currency"),
        "amount_paid": invoice.get("amount_paid", 0),
        "amount_due": invoice.get("amount_due", 0),
        "created_at": datetime.fromtimestamp(invoice["created"], timezone.utc) if invoice.get("created") else None,
        "hosted_invoice_url": invoice.get("hosted_invoice_url"),
        "invoice_pdf": invoice.get("invoice_pdf"),
    } for invoice in response.json().get("data", [])]}


async def _set_cancellation(clinic_id: UUID, *, cancel_at_period_end: bool, context: AuthContext):
    subscription, clinic = PlatformSubscriptionRepository(context.db).get_for_clinic(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    if subscription is None or not subscription.stripe_subscription_id:
        raise HTTPException(status_code=409, detail="This clinic has no Stripe subscription to update.")
    if subscription.cancel_at_period_end == cancel_at_period_end:
        return _subscription_read(subscription, clinic)
    if not settings.stripe_secret_key:
        raise HTTPException(status_code=503, detail="Stripe is not configured on the server.")
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            f"https://api.stripe.com/v1/subscriptions/{subscription.stripe_subscription_id}",
            data={"cancel_at_period_end": "true" if cancel_at_period_end else "false"},
            auth=(settings.stripe_secret_key.get_secret_value(), ""),
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail="Stripe could not update the subscription cancellation.")
    stripe_subscription = response.json()
    subscription.status = stripe_subscription.get("status") or subscription.status
    subscription.cancel_at_period_end = bool(stripe_subscription.get("cancel_at_period_end"))
    context.db.commit()
    context.db.refresh(subscription)
    return _subscription_read(subscription, clinic)


@router.post("/clinics/{clinic_id}/subscription/cancel")
async def platform_schedule_cancellation(
    clinic_id: UUID,
    context: AuthContext = Depends(require_platform_admin),
):
    return await _set_cancellation(clinic_id, cancel_at_period_end=True, context=context)


@router.post("/clinics/{clinic_id}/subscription/resume")
async def platform_resume_subscription(
    clinic_id: UUID,
    context: AuthContext = Depends(require_platform_admin),
):
    return await _set_cancellation(clinic_id, cancel_at_period_end=False, context=context)
