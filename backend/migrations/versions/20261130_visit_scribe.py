"""Persist consent-gated LiveKit visit scribe sessions and transcripts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261130_visit_scribe"
down_revision = "20261130_user_totp_mfa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "visit_scribe_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("clinic_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("visit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("clinician_staff_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("room_name", sa.String(length=150), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column("consent_recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("draft_generation_status", sa.String(length=20), server_default="not_started", nullable=False),
        sa.Column("drafts_generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["visit_id"], ["visits.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["clinician_staff_id"], ["staff_members.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("room_name"),
        sa.UniqueConstraint("clinic_id", "visit_id", name="uq_visit_scribe_clinic_visit"),
    )
    op.create_index("ix_visit_scribe_sessions_clinic_id", "visit_scribe_sessions", ["clinic_id"])
    op.create_index("ix_visit_scribe_sessions_visit_id", "visit_scribe_sessions", ["visit_id"])
    op.create_index(
        "ix_visit_scribe_sessions_clinic_status", "visit_scribe_sessions", ["clinic_id", "status"]
    )

    op.create_table(
        "visit_transcript_segments",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("clinic_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("visit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(length=12000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["visit_id"], ["visits.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id"], ["visit_scribe_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "sequence_no", name="uq_visit_transcript_session_sequence"),
    )
    op.create_index("ix_visit_transcript_segments_clinic_id", "visit_transcript_segments", ["clinic_id"])
    op.create_index("ix_visit_transcript_segments_visit_id", "visit_transcript_segments", ["visit_id"])
    op.create_index(
        "ix_visit_transcript_visit_created", "visit_transcript_segments", ["clinic_id", "visit_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_visit_transcript_visit_created", table_name="visit_transcript_segments")
    op.drop_index("ix_visit_transcript_segments_visit_id", table_name="visit_transcript_segments")
    op.drop_index("ix_visit_transcript_segments_clinic_id", table_name="visit_transcript_segments")
    op.drop_table("visit_transcript_segments")
    op.drop_index("ix_visit_scribe_sessions_clinic_status", table_name="visit_scribe_sessions")
    op.drop_index("ix_visit_scribe_sessions_visit_id", table_name="visit_scribe_sessions")
    op.drop_index("ix_visit_scribe_sessions_clinic_id", table_name="visit_scribe_sessions")
    op.drop_table("visit_scribe_sessions")
