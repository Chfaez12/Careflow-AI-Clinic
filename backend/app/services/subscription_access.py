"""One place that decides whether a clinic's subscription currently grants access.

Stripe-managed subscriptions keep their own status (Stripe moves a trial to active
or past_due). A trial granted by the platform owner has no Stripe subscription,
so nothing would ever end it: it expires here when its period end passes.
"""

from datetime import datetime, timezone

ACCESS_STATUSES = {"active", "trialing"}


def is_manual_trial(subscription) -> bool:
    return bool(
        subscription is not None
        and subscription.status == "trialing"
        and not subscription.stripe_subscription_id
    )


def effective_status(subscription, now: datetime | None = None) -> str | None:
    if subscription is None:
        return None
    if is_manual_trial(subscription):
        end = subscription.current_period_end
        if end is None or end <= (now or datetime.now(timezone.utc)):
            return "trial_expired"
    return subscription.status


def subscription_grants_access(subscription) -> bool:
    return effective_status(subscription) in ACCESS_STATUSES
