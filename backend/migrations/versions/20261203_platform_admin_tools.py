"""Platform admin tools: platform audit trail, announcements, clinic feature switches."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261203_platform_admin_tools"
down_revision = "20261202_lock_data_api"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("clinics", sa.Column("ai_scribe_enabled", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("clinics", sa.Column("voice_assistant_enabled", sa.Boolean(), nullable=False, server_default=sa.true()))

    op.create_table(
        "platform_audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("target_type", sa.String(length=50), nullable=False),
        sa.Column("target_id", sa.String(length=100), nullable=True),
        sa.Column("clinic_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("clinics.id", ondelete="SET NULL"), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_platform_audit_events_created", "platform_audit_events", ["created_at"])
    op.create_index("ix_platform_audit_events_actor_user_id", "platform_audit_events", ["actor_user_id"])
    op.create_index("ix_platform_audit_events_clinic_id", "platform_audit_events", ["clinic_id"])

    op.create_table(
        "platform_announcements",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("level", sa.String(length=20), nullable=False, server_default="info"),
        sa.Column("starts_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Keep the new tables away from the Supabase Data API, like every other table
    # (see 20261202_lock_data_api). Skipped on plain PostgreSQL.
    op.execute(
        """
        DO $$
        DECLARE t text;
        BEGIN
            FOREACH t IN ARRAY ARRAY['platform_audit_events', 'platform_announcements'] LOOP
                EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon', t);
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    EXECUTE format('REVOKE ALL ON TABLE public.%I FROM authenticated', t);
                END IF;
            END LOOP;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.drop_table("platform_announcements")
    op.drop_index("ix_platform_audit_events_clinic_id", table_name="platform_audit_events")
    op.drop_index("ix_platform_audit_events_actor_user_id", table_name="platform_audit_events")
    op.drop_index("ix_platform_audit_events_created", table_name="platform_audit_events")
    op.drop_table("platform_audit_events")
    op.drop_column("clinics", "voice_assistant_enabled")
    op.drop_column("clinics", "ai_scribe_enabled")
