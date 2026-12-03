"""Clinic suspension: suspended clinics and the staff accounts the suspension disabled."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261203_clinic_suspension"
down_revision = "20261203_platform_admin_tools"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("clinics", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("clinics", sa.Column("suspension_reason", sa.String(length=500), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "suspended_by_clinic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clinics.id", ondelete="SET NULL", name="fk_users_suspended_by_clinic_id"),
            nullable=True,
        ),
    )
    op.create_index("ix_users_suspended_by_clinic_id", "users", ["suspended_by_clinic_id"])


def downgrade() -> None:
    op.drop_index("ix_users_suspended_by_clinic_id", table_name="users")
    op.drop_constraint("fk_users_suspended_by_clinic_id", "users", type_="foreignkey")
    op.drop_column("users", "suspended_by_clinic_id")
    op.drop_column("clinics", "suspension_reason")
    op.drop_column("clinics", "suspended_at")
