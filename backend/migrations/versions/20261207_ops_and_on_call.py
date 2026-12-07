"""Visit timing for wait-time reports, and on-call staff for emergency alerts.

* visits.in_room_at / consultation_started_at: when the patient was moved into a
  room and when the doctor started the consultation (visits.started_at is the
  check-in time). Existing visits are filled from their outbox events.
* staff_members.is_on_call: doctors who receive emergency message alerts.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261207_ops_and_on_call"
down_revision = "20261203_claim_billing_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("visits", sa.Column("in_room_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("visits", sa.Column("consultation_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("staff_members", sa.Column("is_on_call", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute(
        """
        UPDATE visits v SET in_room_at = e.first_at
        FROM (SELECT aggregate_id, MIN(created_at) AS first_at FROM outbox_events
              WHERE event_type = 'visit.in_room' GROUP BY aggregate_id) e
        WHERE e.aggregate_id = v.id::text AND v.in_room_at IS NULL
        """
    )
    op.execute(
        """
        UPDATE visits v SET consultation_started_at = e.first_at
        FROM (SELECT aggregate_id, MIN(created_at) AS first_at FROM outbox_events
              WHERE event_type = 'visit.started' GROUP BY aggregate_id) e
        WHERE e.aggregate_id = v.id::text AND v.consultation_started_at IS NULL
        """
    )


def downgrade() -> None:
    op.drop_column("staff_members", "is_on_call")
    op.drop_column("visits", "consultation_started_at")
    op.drop_column("visits", "in_room_at")
