"""Lock every public table away from the Supabase Data API.

Supabase exposes tables in the ``public`` schema through its REST/GraphQL Data
API to the ``anon`` and ``authenticated`` roles. The FastAPI backend is the only
supported way to reach CareFlow data: it connects as the table owner and
enforces clinic membership itself.

Migration 20261102 locked the 17 tables that existed then. Tables added later
(transcripts, vitals, conditions, import errors, notifications, payments, ...)
were never locked. This migration:

1. enables row level security on *every* table in ``public`` (no policies are
   added, so the Data API roles can read or write nothing), and
2. revokes all table, sequence and function privileges from ``anon`` and
   ``authenticated``, and
3. changes the default privileges of the migrating role so tables created by
   future migrations start out locked as well.

The backend is unaffected: the table owner bypasses row level security, which
is how the tables locked in 20261102 already work.

On plain PostgreSQL (no Supabase roles) the role statements are skipped.
"""

from alembic import op

revision = "20261202_lock_data_api"
down_revision = "20261201_scribe_drafts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE
            t record;
            has_anon boolean := EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon');
            has_authenticated boolean := EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated');
        BEGIN
            FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
                EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t.tablename);
                IF has_anon THEN
                    EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon', t.tablename);
                END IF;
                IF has_authenticated THEN
                    EXECUTE format('REVOKE ALL ON TABLE public.%I FROM authenticated', t.tablename);
                END IF;
            END LOOP;

            IF has_anon THEN
                REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon;
                REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM anon;
                ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon;
                ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon;
                ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE EXECUTE ON FUNCTIONS FROM anon;
            END IF;
            IF has_authenticated THEN
                REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated;
                REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM authenticated;
                ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM authenticated;
                ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM authenticated;
                ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE EXECUTE ON FUNCTIONS FROM authenticated;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    # Intentionally left empty: re-exposing patient data through the Data API
    # is never a safe rollback. Restore individual grants by hand if required.
    pass
