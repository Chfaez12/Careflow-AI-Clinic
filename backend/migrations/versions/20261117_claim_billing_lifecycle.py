"""Add claim adjudication and patient payment tracking."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261117_claim_billing_lifecycle"
down_revision = "20261116_remove_patient_waitlist"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("claims", sa.Column("payer_paid_amount", sa.Numeric(12, 2), server_default="0", nullable=False), schema="public")
    op.add_column("claims", sa.Column("patient_responsibility", sa.Numeric(12, 2), server_default="0", nullable=False), schema="public")
    op.add_column("claims", sa.Column("adjustment_amount", sa.Numeric(12, 2), server_default="0", nullable=False), schema="public")
    op.add_column("claims", sa.Column("denial_reason", sa.Text(), nullable=True), schema="public")
    op.add_column("claims", sa.Column("adjudicated_at", sa.DateTime(timezone=True), nullable=True), schema="public")
    op.create_table(
        "claim_payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("clinic_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("claim_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("received_by_staff_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("payment_method", sa.String(length=30), nullable=False),
        sa.Column("reference", sa.String(length=200), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount > 0", name="claim_payment_amount_positive"),
        sa.CheckConstraint(
            "payment_method IN ('cash', 'card', 'bank_transfer', 'mobile_wallet', 'other')",
            name="claim_payment_method_valid",
        ),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["received_by_staff_id"], ["staff_members.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        schema="public",
    )
    op.create_index("ix_claim_payments_clinic_id", "claim_payments", ["clinic_id"], schema="public")
    op.create_index("ix_claim_payments_claim_id", "claim_payments", ["claim_id"], schema="public")


def downgrade() -> None:
    op.drop_index("ix_claim_payments_claim_id", table_name="claim_payments", schema="public")
    op.drop_index("ix_claim_payments_clinic_id", table_name="claim_payments", schema="public")
    op.drop_table("claim_payments", schema="public")
    op.drop_column("claims", "adjudicated_at", schema="public")
    op.drop_column("claims", "denial_reason", schema="public")
    op.drop_column("claims", "adjustment_amount", schema="public")
    op.drop_column("claims", "patient_responsibility", schema="public")
    op.drop_column("claims", "payer_paid_amount", schema="public")
