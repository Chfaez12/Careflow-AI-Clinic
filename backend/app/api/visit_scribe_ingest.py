"""Private service-to-service transcript ingestion for the LiveKit doctor scribe."""

import logging
import hmac
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import get_db
from app.models.ai_suggestion import AISuggestion
from app.models.audit_event import AuditEvent
from app.models.visit_scribe_session import VisitTranscriptSegment
from app.repositories.doctor_portal import DoctorPortalRepository
from app.services.draft_dedupe import merge_lab_orders, merge_prescriptions, name_keys
from app.schemas.visit_scribe import (
    ScribeDraftBundle,
    ScribeDraftResult,
    ScribeStatusRead,
    TranscriptSegmentCreate,
    TranscriptSegmentRead,
)

router = APIRouter(prefix="/internal/visit-scribe", tags=["Internal Visit Scribe"])

logger = logging.getLogger(__name__)


@router.post(
    "/sessions/{session_id}/transcript-segments",
    response_model=TranscriptSegmentRead,
    status_code=status.HTTP_201_CREATED,
)
def ingest_transcript_segment(
    session_id: UUID,
    body: TranscriptSegmentCreate,
    x_scribe_ingest_token: str | None = Header(default=None, alias="X-Scribe-Ingest-Token"),
    db: Session = Depends(get_db),
):
    expected = settings.scribe_ingest_token
    if expected is None or not x_scribe_ingest_token or not hmac.compare_digest(
        x_scribe_ingest_token, expected.get_secret_value()
    ):
        logger.warning("Scribe transcript rejected: invalid service credentials (session=%s)", session_id)
        raise HTTPException(status_code=401, detail="Invalid scribe service credentials.")

    repository = DoctorPortalRepository(db)
    scribe = repository.get_scribe_session(session_id)
    if scribe is None:
        raise HTTPException(status_code=404, detail="Scribe session not found.")
    visit = repository.get_visit(scribe.clinic_id, scribe.visit_id)
    now = datetime.now(timezone.utc)
    accepts_shutdown_flush = (
        scribe.status == "ended"
        and scribe.ended_at is not None
        and now <= scribe.ended_at + timedelta(minutes=5)
    )
    visit_status = visit.status.casefold() if visit is not None else None
    visit_can_receive_transcript = visit_status in {"arrived", "in_room", "in_progress"} or (
        accepts_shutdown_flush and visit_status == "completed"
    )
    if (
        (scribe.status != "active" and not accepts_shutdown_flush)
        or visit is None
        or not visit.recording_consent
        or visit.recording_consent_at is None
        or not visit_can_receive_transcript
    ):
        logger.info("Scribe transcript refused: ingestion closed (session=%s)", session_id)
        raise HTTPException(status_code=409, detail="Transcript ingestion is closed for this visit.")

    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Transcript text cannot be blank.")
    existing = repository.get_transcript_segment(scribe.id, body.sequence_no)
    if existing is not None:
        if existing.text != text:
            raise HTTPException(status_code=409, detail="This transcript sequence number already has different content.")
        return existing

    segment = VisitTranscriptSegment(
        clinic_id=scribe.clinic_id,
        visit_id=scribe.visit_id,
        session_id=scribe.id,
        sequence_no=body.sequence_no,
        text=text,
    )
    repository.add_transcript_segment(segment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = repository.get_transcript_segment(scribe.id, body.sequence_no)
        if existing is None or existing.text != text:
            raise HTTPException(status_code=409, detail="Conflicting transcript sequence number.")
        return existing
    db.refresh(segment)
    return segment


@router.post("/sessions/{session_id}/complete", response_model=ScribeStatusRead)
def complete_scribe_session(
    session_id: UUID,
    x_scribe_ingest_token: str | None = Header(default=None, alias="X-Scribe-Ingest-Token"),
    db: Session = Depends(get_db),
):
    expected = settings.scribe_ingest_token
    if expected is None or not x_scribe_ingest_token or not hmac.compare_digest(
        x_scribe_ingest_token, expected.get_secret_value()
    ):
        raise HTTPException(status_code=401, detail="Invalid scribe service credentials.")
    scribe = DoctorPortalRepository(db).get_scribe_session(session_id)
    if scribe is None:
        raise HTTPException(status_code=404, detail="Scribe session not found.")
    changed = False
    if scribe.status == "active":
        scribe.status = "ended"
        scribe.ended_at = datetime.now(timezone.utc)
        changed = True
    if scribe.draft_generation_status == "not_started":
        scribe.draft_generation_status = "not_available"
        scribe.drafts_generated_at = datetime.now(timezone.utc)
        changed = True
    if changed:
        db.commit()
        db.refresh(scribe)
    return ScribeStatusRead(
        session_id=scribe.id,
        visit_id=scribe.visit_id,
        status=scribe.status,
        draft_generation_status=scribe.draft_generation_status,
        started_at=scribe.started_at,
        ended_at=scribe.ended_at,
    )


@router.post("/sessions/{session_id}/drafts", response_model=ScribeDraftResult)
def create_scribe_drafts(
    session_id: UUID,
    body: ScribeDraftBundle,
    x_scribe_ingest_token: str | None = Header(default=None, alias="X-Scribe-Ingest-Token"),
    db: Session = Depends(get_db),
):
    expected = settings.scribe_ingest_token
    if expected is None or not x_scribe_ingest_token or not hmac.compare_digest(
        x_scribe_ingest_token, expected.get_secret_value()
    ):
        raise HTTPException(status_code=401, detail="Invalid scribe service credentials.")

    repository = DoctorPortalRepository(db)
    scribe = repository.get_scribe_session(session_id)
    if scribe is None:
        raise HTTPException(status_code=404, detail="Scribe session not found.")
    scribe = repository.get_scribe_session_for_visit(scribe.clinic_id, scribe.visit_id, for_update=True)
    if scribe is None:
        raise HTTPException(status_code=404, detail="Scribe session not found.")
    visit = repository.get_visit(scribe.clinic_id, scribe.visit_id)
    now = datetime.now(timezone.utc)
    # The draft model runs after the scribe stops. A doctor who completes the visit
    # straight away would otherwise lose the drafts, so allow the same 5-minute
    # grace window that transcript segments already get.
    recently_completed = (
        visit is not None
        and visit.status.casefold() == "completed"
        and visit.ended_at is not None
        and now <= visit.ended_at + timedelta(minutes=5)
    )
    if (
        scribe.status not in {"active", "ended"}
        or visit is None
        or not visit.recording_consent
        or visit.recording_consent_at is None
        or not (visit.status.casefold() in {"arrived", "in_room", "in_progress"} or recently_completed)
    ):
        logger.info("Scribe drafts refused: visit closed (session=%s)", session_id)
        raise HTTPException(status_code=409, detail="Draft generation is closed for this visit.")

    source_key = str(scribe.id)
    suggestions = repository.list_suggestions(scribe.clinic_id, scribe.visit_id)
    generated_ids = [
        item.id for item in suggestions
        if (item.structured_data or {}).get("source_session_id") == source_key
    ]
    if scribe.draft_generation_status == "generated":
        return ScribeDraftResult(
            session_id=scribe.id,
            generation_status=scribe.draft_generation_status,
            suggestion_ids=generated_ids,
            generated_at=scribe.drafts_generated_at,
        )

    segment_ids = [
        str(item.id)
        for item in repository.list_transcript_segments(scribe.clinic_id, scribe.visit_id, scribe.id)
    ]
    candidates: list[tuple[str, str, dict]] = []
    if body.note is not None:
        sections = [
            (name.title(), value.strip())
            for name, value in body.note.model_dump().items()
            if value and value.strip()
        ]
        content = "DRAFT — AI-generated; requires clinician review and signature.\n\n" + "\n\n".join(
            f"{name}:\n{value}" for name, value in sections
        )
        candidates.append(("note", content, {"draft": body.note.model_dump()}))
    # One draft per medicine and per test, even if the model named it twice ("Paracetamol"
    # and "Paracetamol 500 mg", or in both prescription lists), and nothing already
    # suggested for this visit is suggested again.
    already_suggested_meds: list[set[str]] = []
    already_suggested_tests: list[set[str]] = []
    for item in suggestions:
        draft = (item.structured_data or {}).get("draft") or {}
        if item.suggestion_type == "prescription":
            already_suggested_meds.append(name_keys(draft.get("medication_name")))
        elif item.suggestion_type == "lab_order":
            already_suggested_tests.append(name_keys(draft.get("test_name")))
    medicines = merge_prescriptions(
        [item.model_dump() for item in body.prescriptions]
        + [item.model_dump() for item in body.incomplete_prescriptions]
    )
    skipped_duplicates = 0
    for draft in medicines:
        keys = name_keys(draft.get("medication_name"))
        if keys and any(keys & existing for existing in already_suggested_meds):
            skipped_duplicates += 1
            continue
        missing = [field for field in ("dose", "route", "frequency") if not (draft.get(field) or "").strip()]
        if not missing:
            content = (
                "DRAFT prescription suggestion — verify medication, dose, route, and frequency before saving.\n"
                f"Medication: {draft['medication_name']}\nDose: {draft['dose']}\n"
                f"Route: {draft['route']}\nFrequency: {draft['frequency']}"
            )
            candidates.append(("prescription", content, {"draft": draft}))
            continue

        def shown(key: str) -> str:
            return (draft.get(key) or "").strip() or "NOT STATED"

        content = (
            "INCOMPLETE prescription suggestion — the conversation did not state: "
            f"{', '.join(missing)}. Enter the missing details before creating the order.\n"
            f"Medication: {draft['medication_name']}\nDose: {shown('dose')}\n"
            f"Route: {shown('route')}\nFrequency: {shown('frequency')}"
        )
        candidates.append(("prescription", content, {"draft": draft, "incomplete": True, "missing_fields": missing}))
    for draft in merge_lab_orders([item.model_dump() for item in body.lab_orders]):
        keys = name_keys(draft.get("test_name"))
        if keys and any(keys & existing for existing in already_suggested_tests):
            skipped_duplicates += 1
            continue
        content = (
            "DRAFT lab-order suggestion — requires clinician review.\n"
            f"Test: {draft['test_name']}\nPriority: {draft['priority']}"
        )
        candidates.append(("lab_order", content, {"draft": draft}))
    if skipped_duplicates:
        logger.info("Scribe drafts: skipped %d duplicate item(s) (session=%s)", skipped_duplicates, scribe.id)

    for suggestion_type, content, structured in candidates:
        structured.update({
            "source_session_id": source_key,
            "source_transcript_segment_ids": segment_ids,
            "requires_clinician_review": True,
        })
        repository.add(AISuggestion(
            clinic_id=scribe.clinic_id,
            patient_id=visit.patient_id,
            visit_id=visit.id,
            created_by_staff_id=scribe.clinician_staff_id,
            suggestion_type=suggestion_type,
            content=content,
            structured_data=structured,
            model_name=body.model_name,
            model_version=body.model_version,
            status="pending",
        ))
    scribe.draft_generation_status = "generated"
    scribe.drafts_generated_at = datetime.now(timezone.utc)
    db.flush()
    generated_ids = [
        item.id for item in repository.list_suggestions(scribe.clinic_id, scribe.visit_id)
        if (item.structured_data or {}).get("source_session_id") == source_key
    ]
    db.add(AuditEvent(
        clinic_id=scribe.clinic_id,
        actor_staff_id=scribe.clinician_staff_id,
        patient_id=visit.patient_id,
        action="visit.scribe.drafts_generated",
        resource_type="visit_scribe_session",
        resource_id=str(scribe.id),
        details={"model_name": body.model_name, "suggestion_count": len(generated_ids)},
    ))
    db.commit()
    logger.info("Scribe drafts saved (session=%s, suggestions=%d)", scribe.id, len(generated_ids))
    return ScribeDraftResult(
        session_id=scribe.id,
        generation_status=scribe.draft_generation_status,
        suggestion_ids=generated_ids,
        generated_at=scribe.drafts_generated_at,
    )
