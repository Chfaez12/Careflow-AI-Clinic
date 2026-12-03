"""Claims: self-pay or insurance billing."""

from alembic import op
import sqlalchemy as sa


revision = "20261203_claim_billing_type"
down_revision = "20261203_susp_src"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Claims created before this change all went through the insurance steps.
    op.add_column(
        "claims",
        sa.Column("billing_type", sa.String(length=20), nullable=False, server_default="insurance"),
    )


def downgrade() -> None:
    op.drop_column("claims", "billing_type")
