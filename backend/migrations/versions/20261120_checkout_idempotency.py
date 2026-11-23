"""Persist Stripe Checkout idempotency keys per clinic."""

from alembic import op
import sqlalchemy as sa


revision = "20261120_checkout_idempotency"
down_revision = "20261119_stripe_subs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "clinic_subscriptions",
        sa.Column("stripe_checkout_idempotency_key", sa.String(length=255), nullable=True),
    )
    op.create_unique_constraint(
        "uq_clinic_subscriptions_stripe_checkout_idempotency_key",
        "clinic_subscriptions",
        ["stripe_checkout_idempotency_key"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_clinic_subscriptions_stripe_checkout_idempotency_key",
        "clinic_subscriptions",
        type_="unique",
    )
    op.drop_column("clinic_subscriptions", "stripe_checkout_idempotency_key")
