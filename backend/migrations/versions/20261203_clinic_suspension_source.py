"""Record why a clinic was suspended (platform button or its clinic admin was disabled)."""

from alembic import op
import sqlalchemy as sa


revision = "20261203_susp_src"
down_revision = "20261203_clinic_suspension"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("clinics", sa.Column("suspension_source", sa.String(length=30), nullable=True))
    # Suspensions made before this migration came from the platform button.
    op.execute("UPDATE clinics SET suspension_source = 'platform' WHERE suspended_at IS NOT NULL")


def downgrade() -> None:
    op.drop_column("clinics", "suspension_source")
