"""Stripe Checkout, subscription status, and webhook endpoints."""

import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.services.subscription_access import effective_status, is_manual_trial
from app.core.config import settings
from app.db import get_db
from app.dependencies.auth import AuthContext, require_clinic_role
from app.models.stripe_webhook_event import StripeWebhookEvent
from app.repositories.clinics import ClinicRepository
from app.repositories.subscriptions import SubscriptionRepository


router = APIRouter(prefix="/api/v1/subscriptions", tags=["SaaS Subscriptions"])
logger = logging.getLogger(__name__)


class CheckoutRequest(BaseModel):
    interval: Literal["month", "year"]


def _stripe_key() -> str:
    if not settings.stripe_secret_key:
        raise HTTPException(status_code=503, detail="Stripe is not configured on the server.")
    return settings.stripe_secret_key.get_secret_value()


def _price_id(interval: str) -> str:
    price = settings.stripe_price_monthly_id if interval == "month" else settings.stripe_price_yearly_id
    if not price:
        raise HTTPException(status_code=503, detail=f"Stripe {interval} price is not configured.")
    return price


@router.post("/{clinic_id}/checkout")
async def create_checkout_session(
    clinic_id: UUID,
    body: CheckoutRequest,
    context: AuthContext = Depends(require_clinic_role("clinic_admin", subscription_required=False)),
):
    # Lock a stable parent row so first-time checkouts are serialized even
    # before a clinic_subscriptions row exists.
    clinic = ClinicRepository(context.db).get_for_update(clinic_id)
    if clinic is None:
        raise HTTPException(status_code=404, detail="Clinic not found.")
    repository = SubscriptionRepository(context.db)
    subscription = repository.get_for_clinic(clinic_id)
    # A trial granted by the platform owner is not a Stripe subscription: the clinic
    # must still be able to subscribe during or after it.
    if subscription and subscription.status in {"active", "trialing", "past_due", "unpaid"} and not is_manual_trial(subscription):
        raise HTTPException(status_code=409, detail="This clinic already has a subscription. Manage it from the billing portal.")
    if subscription and subscription.stripe_checkout_session_id:
        async with httpx.AsyncClient(timeout=20) as client:
            existing_response = await client.get(
                f"https://api.stripe.com/v1/checkout/sessions/{subscription.stripe_checkout_session_id}",
                auth=(_stripe_key(), ""),
            )
        if existing_response.is_error:
            raise HTTPException(status_code=502, detail="Could not verify the previous Stripe checkout. Refresh subscription status before trying again.")
        existing_session = existing_response.json()
        if existing_session.get("status") == "open":
            if subscription.plan_interval != body.interval:
                raise HTTPException(
                    status_code=409,
                    detail="A checkout for a different billing interval is already open. Complete or let it expire before changing plans.",
                )
            return {"checkout_url": existing_session.get("url"), "session_id": existing_session.get("id"), "resumed": True}
        if existing_session.get("status") == "complete":
            raise HTTPException(status_code=409, detail="This checkout is already complete and is syncing with CareFlow. Refresh subscription status; do not pay again.")
        subscription.stripe_checkout_session_id = None
        subscription.stripe_checkout_idempotency_key = None

    if subscription is None:
        subscription = repository.get_or_create(clinic_id)

    configured_price_id = _price_id(body.interval)
    if subscription.stripe_checkout_idempotency_key:
        if subscription.plan_interval != body.interval:
            raise HTTPException(
                status_code=409,
                detail="A checkout for a different billing interval is already being created. Retry after it finishes.",
            )
        idempotency_key = subscription.stripe_checkout_idempotency_key
        # Keep the original parameters paired with the persisted key if Stripe
        # configuration changes while a request is being retried.
        price_id = subscription.price_id or configured_price_id
    else:
        idempotency_key = str(uuid4())
        price_id = configured_price_id
        subscription.plan_interval = body.interval
        subscription.price_id = price_id
        subscription.stripe_checkout_idempotency_key = idempotency_key
        # Persist the key before contacting Stripe. Concurrent requests and
        # retries after a network timeout will therefore use the same key.
        context.db.commit()

    form: dict[str, str] = {
        "mode": "subscription",
        "line_items[0][price]": price_id,
        "line_items[0][quantity]": "1",
        "client_reference_id": str(clinic_id),
        "customer_email": clinic.email,
        "metadata[clinic_id]": str(clinic_id),
        "subscription_data[metadata][clinic_id]": str(clinic_id),
        "success_url": f"{settings.frontend_url.rstrip('/')}/billing/success?clinic_id={clinic_id}&session_id={{CHECKOUT_SESSION_ID}}",
        "cancel_url": f"{settings.frontend_url.rstrip('/')}/billing/cancelled?clinic_id={clinic_id}",
    }
    if subscription and subscription.stripe_customer_id:
        form.pop("customer_email", None)
        form["customer"] = subscription.stripe_customer_id

    headers = {"Idempotency-Key": idempotency_key}
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            "https://api.stripe.com/v1/checkout/sessions",
            data=form,
            auth=(_stripe_key(), ""),
            headers=headers,
        )
    if response.is_error:
        # Stripe 4xx responses are definitive request failures. Release the
        # reserved key so corrected configuration/requests can start cleanly.
        # Keep it on 5xx so an ambiguous retry remains idempotent.
        if response.status_code < 500:
            subscription.stripe_checkout_idempotency_key = None
            context.db.commit()
        raise HTTPException(status_code=502, detail="Stripe could not create a checkout session.")
    data = response.json()
    subscription.plan_interval = body.interval
    subscription.price_id = price_id
    subscription.stripe_checkout_session_id = data.get("id")
    context.db.commit()
    return {"checkout_url": data.get("url"), "session_id": data.get("id")}


@router.get("/{clinic_id}")
def get_subscription(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role(
        "clinic_admin", "doctor", "nurse", "receptionist", "billing_staff", "patient",
        subscription_required=False,
    )),
):
    record = SubscriptionRepository(context.db).get_for_clinic(clinic_id)
    if record is None:
        return {"clinic_id": clinic_id, "status": "not_subscribed", "plan_interval": None}
    return {
        "clinic_id": record.clinic_id,
        "status": effective_status(record),
        "manual_trial": is_manual_trial(record),
        "plan_interval": record.plan_interval,
        "current_period_end": record.current_period_end,
        "cancel_at_period_end": record.cancel_at_period_end,
        "can_manage_billing": bool(record.stripe_customer_id),
        "checkout_pending": bool(
            record.stripe_checkout_session_id
            and record.status not in {"active", "trialing"}
        ),
    }


@router.post("/{clinic_id}/sync")
async def sync_subscription_from_stripe(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("clinic_admin", subscription_required=False)),
):
    """Reconcile local subscription state against Stripe after a checkout return."""
    record = SubscriptionRepository(context.db).get_for_clinic(clinic_id)
    if not record:
        raise HTTPException(status_code=404, detail="No checkout or subscription exists for this clinic yet.")
    stripe_subscription_id = record.stripe_subscription_id
    checkout_url = None
    checkout_state = None
    if record.stripe_checkout_session_id:
        async with httpx.AsyncClient(timeout=20) as client:
            session_response = await client.get(
                f"https://api.stripe.com/v1/checkout/sessions/{record.stripe_checkout_session_id}",
                params={"expand[]": "subscription"},
                auth=(_stripe_key(), ""),
            )
        if session_response.is_error:
            raise HTTPException(status_code=502, detail="Could not retrieve the clinic’s Stripe checkout session.")
        session = session_response.json()
        checkout_state = session.get("status")
        checkout_url = session.get("url")
        if checkout_state == "expired":
            record.stripe_checkout_session_id = None
            record.stripe_checkout_idempotency_key = None
            context.db.commit()
            return get_subscription(clinic_id, context)
        if checkout_state == "open":
            return {
                **get_subscription(clinic_id, context),
                "checkout_pending": True,
                "checkout_url": checkout_url,
            }
        if checkout_state == "complete":
            stripe_subscription_id = _customer_id(session.get("subscription")) or stripe_subscription_id
            record.stripe_subscription_id = stripe_subscription_id or record.stripe_subscription_id
            record.stripe_customer_id = _customer_id(session.get("customer")) or record.stripe_customer_id
    if not stripe_subscription_id:
        raise HTTPException(status_code=409, detail="Stripe has not attached a subscription to this checkout yet.")
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            f"https://api.stripe.com/v1/subscriptions/{stripe_subscription_id}",
            auth=(_stripe_key(), ""),
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail="Could not retrieve the clinic subscription from Stripe.")
    _sync_subscription(context.db, response.json(), "customer.subscription.updated")
    context.db.commit()
    refreshed = get_subscription(clinic_id, context)
    return {
        **refreshed,
        "checkout_pending": bool(
            record.stripe_checkout_session_id
            and record.status not in {"active", "trialing"}
        ),
        "checkout_state": checkout_state,
    }


@router.post("/{clinic_id}/portal")
async def create_billing_portal_session(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("clinic_admin", subscription_required=False)),
):
    record = SubscriptionRepository(context.db).get_for_clinic(clinic_id)
    if not record or not record.stripe_customer_id:
        raise HTTPException(status_code=409, detail="Complete checkout before opening subscription management.")
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            "https://api.stripe.com/v1/billing_portal/sessions",
            data={"customer": record.stripe_customer_id, "return_url": f"{settings.frontend_url.rstrip('/')}/"},
            auth=(_stripe_key(), ""),
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail="Stripe could not create the billing portal session. Check that the Customer Portal is enabled in Stripe.")
    data = response.json()
    return {"portal_url": data.get("url")}


@router.post("/{clinic_id}/cancel")
async def schedule_subscription_cancellation(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("clinic_admin", subscription_required=False)),
):
    """Stop renewal at the end of the current paid period, preserving access until then."""
    record = SubscriptionRepository(context.db).get_for_clinic(clinic_id)
    if not record or not record.stripe_subscription_id:
        raise HTTPException(status_code=409, detail="This clinic has no Stripe subscription to cancel.")
    if record.cancel_at_period_end:
        return get_subscription(clinic_id, context)
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            f"https://api.stripe.com/v1/subscriptions/{record.stripe_subscription_id}",
            data={"cancel_at_period_end": "true"},
            auth=(_stripe_key(), ""),
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail="Stripe could not schedule subscription cancellation.")
    _sync_subscription(context.db, response.json(), "customer.subscription.updated")
    context.db.commit()
    return get_subscription(clinic_id, context)


@router.post("/{clinic_id}/resume")
async def resume_subscription(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("clinic_admin", subscription_required=False)),
):
    """Undo a scheduled cancellation before the current period ends."""
    record = SubscriptionRepository(context.db).get_for_clinic(clinic_id)
    if not record or not record.stripe_subscription_id:
        raise HTTPException(status_code=409, detail="This clinic has no Stripe subscription to resume.")
    if not record.cancel_at_period_end:
        raise HTTPException(status_code=409, detail="This subscription does not have a scheduled cancellation.")
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            f"https://api.stripe.com/v1/subscriptions/{record.stripe_subscription_id}",
            data={"cancel_at_period_end": "false"},
            auth=(_stripe_key(), ""),
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail="Stripe could not resume this subscription.")
    _sync_subscription(context.db, response.json(), "customer.subscription.updated")
    context.db.commit()
    return get_subscription(clinic_id, context)


@router.get("/{clinic_id}/invoices")
async def list_subscription_invoices(
    clinic_id: UUID,
    context: AuthContext = Depends(require_clinic_role("clinic_admin", subscription_required=False)),
):
    record = SubscriptionRepository(context.db).get_for_clinic(clinic_id)
    if not record or not record.stripe_customer_id:
        return {"items": []}
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            "https://api.stripe.com/v1/invoices",
            params={"customer": record.stripe_customer_id, "limit": 20},
            auth=(_stripe_key(), ""),
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail="Could not retrieve invoices from Stripe.")
    items = response.json().get("data", [])
    return {"items": [{
        "id": item.get("id"),
        "number": item.get("number"),
        "status": item.get("status"),
        "currency": item.get("currency"),
        "amount_paid": item.get("amount_paid", 0),
        "amount_due": item.get("amount_due", 0),
        "created_at": datetime.fromtimestamp(item["created"], timezone.utc) if item.get("created") else None,
        "hosted_invoice_url": item.get("hosted_invoice_url"),
        "invoice_pdf": item.get("invoice_pdf"),
    } for item in items]}


def _verify_signature(payload: bytes, signature_header: str | None, secret: str) -> bool:
    if not signature_header:
        return False
    parts: dict[str, list[str]] = {}
    for item in signature_header.split(","):
        key, separator, value = item.partition("=")
        if separator:
            parts.setdefault(key, []).append(value)
    timestamps = parts.get("t", [])
    if not timestamps:
        return False
    try:
        timestamp = int(timestamps[0])
    except ValueError:
        return False
    if abs(time.time() - timestamp) > 300:
        return False
    signed_payload = str(timestamp).encode() + b"." + payload
    expected = hmac.new(secret.encode(), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, value) for value in parts.get("v1", []))


def _customer_id(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return value.get("id")
    return None


def _sync_subscription(db: Session, obj: dict, event_type: str) -> None:
    customer_id = _customer_id(obj.get("customer"))
    clinic_id_value = (obj.get("metadata") or {}).get("clinic_id")
    record = None
    if clinic_id_value:
        try:
            record = SubscriptionRepository(db).get_or_create(UUID(clinic_id_value))
        except (ValueError, TypeError):
            record = None
    if record is None and customer_id:
        record = SubscriptionRepository(db).get_by_customer(customer_id)
    if record is None:
        return
    if customer_id:
        record.stripe_customer_id = customer_id
    if obj.get("id") and event_type.startswith("customer.subscription."):
        record.stripe_subscription_id = obj["id"]
    record.status = obj.get("status") or record.status
    record.cancel_at_period_end = bool(obj.get("cancel_at_period_end", record.cancel_at_period_end))
    items = ((obj.get("items") or {}).get("data") or [])
    if items:
        price = (items[0].get("price") or {})
        record.price_id = price.get("id") or record.price_id
        interval = (price.get("recurring") or {}).get("interval")
        if interval in {"month", "year"}:
            record.plan_interval = interval
        period_end = items[0].get("current_period_end")
        if period_end:
            record.current_period_end = datetime.fromtimestamp(period_end, timezone.utc)
    if record.status in {"active", "trialing", "canceled", "incomplete_expired"}:
        # Once a paid subscription is confirmed, its old Checkout Session must
        # not block a future subscription after this one is later canceled.
        record.stripe_checkout_session_id = None
        record.stripe_checkout_idempotency_key = None


@router.post("/webhook")
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    db: Session = Depends(get_db),
):
    if not settings.stripe_webhook_secret:
        raise HTTPException(status_code=503, detail="Stripe webhook is not configured.")
    payload = await request.body()
    if not _verify_signature(payload, stripe_signature, settings.stripe_webhook_secret.get_secret_value()):
        raise HTTPException(status_code=400, detail="Invalid Stripe webhook signature.")
    try:
        event = json.loads(payload)
        event_id = event["id"]
        event_type = event["type"]
        obj = event["data"]["object"]
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Malformed Stripe event.") from exc

    if db.get(StripeWebhookEvent, event_id) is not None:
        return {"received": True, "duplicate": True}
    db.add(StripeWebhookEvent(id=event_id, event_type=event_type))
    try:
        if event_type in {"customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"}:
            _sync_subscription(db, obj, event_type)
            if event_type == "customer.subscription.deleted":
                record = SubscriptionRepository(db).get_by_customer(_customer_id(obj.get("customer")) or "")
                if record:
                    record.status = "canceled"
        elif event_type == "checkout.session.completed":
            clinic_id_value = (obj.get("metadata") or {}).get("clinic_id") or obj.get("client_reference_id")
            customer_id = _customer_id(obj.get("customer"))
            if clinic_id_value:
                try:
                    record = SubscriptionRepository(db).get_or_create(UUID(clinic_id_value))
                    record.stripe_customer_id = customer_id or record.stripe_customer_id
                    record.stripe_checkout_session_id = obj.get("id") or record.stripe_checkout_session_id
                    subscription_id = _customer_id(obj.get("subscription"))
                    record.stripe_subscription_id = subscription_id or record.stripe_subscription_id
                    # Reconcile directly with Stripe so access does not depend on
                    # delivery order between checkout.session.completed and the
                    # subscription lifecycle events.
                    if subscription_id:
                        async with httpx.AsyncClient(timeout=20) as client:
                            subscription_response = await client.get(
                                f"https://api.stripe.com/v1/subscriptions/{subscription_id}",
                                auth=(_stripe_key(), ""),
                            )
                        if subscription_response.is_error:
                            raise HTTPException(status_code=502, detail="Could not verify the completed Stripe subscription.")
                        _sync_subscription(db, subscription_response.json(), "customer.subscription.updated")
                except (ValueError, TypeError):
                    pass
        elif event_type in {"invoice.paid", "invoice.payment_failed"}:
            customer_id = _customer_id(obj.get("customer"))
            record = SubscriptionRepository(db).get_by_customer(customer_id or "")
            if record:
                if event_type == "invoice.paid" and record.status in {"past_due", "unpaid"}:
                    record.status = "active"
                elif event_type == "invoice.payment_failed":
                    record.status = "past_due"
        db.commit()
    except Exception:
        db.rollback()
        raise
    logger.info("Processed Stripe webhook event %s (%s)", event_id, event_type)
    return {"received": True}
