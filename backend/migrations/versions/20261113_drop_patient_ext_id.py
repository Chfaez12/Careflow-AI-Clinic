"""Remove the legacy external patient identifier field."""

from alembic import op
import sqlalchemy as sa


revision = "20261113_drop_patient_ext_id"
down_revision = "20261111_signed_note_amendments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index(
        "ix_patients_external_patient_id",
        table_name="patients",
        schema="public",
    )
    op.drop_column("patients", "external_patient_id", schema="public")


def downgrade() -> None:
    # Restores an empty column; values removed by upgrade cannot be recovered.
    op.add_column(
        "patients",
        sa.Column("external_patient_id", sa.String(length=100), nullable=True),
        schema="public",
    )
    op.create_index(
        "ix_patients_external_patient_id",
        "patients",
        ["external_patient_id"],
        unique=False,
        schema="public",
    )
