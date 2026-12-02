from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class VisitScribeSession(Base):
    __tablename__ = "visit_scribe_sessions"
    __table_args__ = (
        UniqueConstraint("clinic_id", "visit_id", name="uq_visit_scribe_clinic_visit"),
        Index("ix_visit_scribe_sessions_clinic_status", "clinic_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), default=uuid4, server_default=func.gen_random_uuid(), primary_key=True
    )
    clinic_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("clinics.id", ondelete="CASCADE"), nullable=False, index=True
    )
    visit_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("visits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    clinician_staff_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("staff_members.id", ondelete="RESTRICT"), nullable=False
    )
    room_name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    consent_recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    draft_generation_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="not_started", server_default="not_started"
    )
    drafts_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VisitTranscriptSegment(Base):
    __tablename__ = "visit_transcript_segments"
    __table_args__ = (
        UniqueConstraint("session_id", "sequence_no", name="uq_visit_transcript_session_sequence"),
        Index("ix_visit_transcript_visit_created", "clinic_id", "visit_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), default=uuid4, server_default=func.gen_random_uuid(), primary_key=True
    )
    clinic_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("clinics.id", ondelete="CASCADE"), nullable=False, index=True
    )
    visit_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("visits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("visit_scribe_sessions.id", ondelete="CASCADE"), nullable=False
    )
    sequence_no: Mapped[int] = mapped_column(nullable=False)
    text: Mapped[str] = mapped_column(String(12000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
