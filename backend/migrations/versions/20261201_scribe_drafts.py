"""Add draft-generation state to existing visit scribe sessions.

The original scribe migration may already be recorded in a database whose
table predates these fields, so this migration repairs that schema drift while
remaining safe for fresh databases where the columns already exist.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261201_scribe_drafts"
down_revision = "20261130_visit_scribe"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    table_name = "visit_scribe_sessions"
    if not inspector.has_table(table_name):
        return

    existing_columns = {column["name"] for column in inspector.get_columns(table_name)}
    if "draft_generation_status" not in existing_columns:
        op.add_column(
            table_name,
            sa.Column(
                "draft_generation_status",
                sa.String(length=20),
                nullable=False,
                server_default="not_started",
            ),
        )
    if "drafts_generated_at" not in existing_columns:
        op.add_column(
            table_name,
            sa.Column("drafts_generated_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    # This is a schema-drift repair: either column may have existed before this
    # revision on a fresh database. Keep both during downgrade rather than risk
    # dropping a column owned by the original migration.
    pass
