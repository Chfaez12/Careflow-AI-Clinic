"""Add per-user TOTP MFA state."""

from alembic import op
import sqlalchemy as sa


revision = "20261130_user_totp_mfa"
down_revision = "20261120_checkout_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("mfa_factor_id", sa.String(length=80), nullable=True))
    op.add_column("users", sa.Column("mfa_pending_factor_id", sa.String(length=80), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "mfa_pending_factor_id")
    op.drop_column("users", "mfa_factor_id")
    op.drop_column("users", "mfa_enabled")
