from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ScribeSessionRead(BaseModel):
    session_id: UUID
    visit_id: UUID
    room_name: str
    server_url: str
    participant_token: str
    status: str
    started_at: datetime
    consent_recorded_at: datetime


class TranscriptSegmentCreate(BaseModel):
    sequence_no: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=12000)


class TranscriptSegmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    session_id: UUID
    sequence_no: int
    text: str
    created_at: datetime


class ScribeStatusRead(BaseModel):
    session_id: UUID
    visit_id: UUID
    status: str
    draft_generation_status: str
    started_at: datetime
    ended_at: datetime | None


class ScribeNoteDraft(BaseModel):
    subjective: str | None = Field(default=None, max_length=12000)
    objective: str | None = Field(default=None, max_length=12000)
    assessment: str | None = Field(default=None, max_length=12000)
    plan: str | None = Field(default=None, max_length=12000)

    @model_validator(mode="after")
    def require_note_content(self):
        if not any(value and value.strip() for value in self.model_dump().values()):
            raise ValueError("The note draft must contain at least one section.")
        return self


class ScribePrescriptionDraft(BaseModel):
    medication_name: str = Field(min_length=1, max_length=200)
    rxnorm_code: str | None = Field(default=None, max_length=50)
    dose: str = Field(min_length=1, max_length=100)
    route: str = Field(min_length=1, max_length=50)
    frequency: str = Field(min_length=1, max_length=100)
    instructions: str | None = Field(default=None, max_length=5000)
    duration_days: int | None = Field(default=None, ge=1, le=3650)


class ScribeIncompletePrescriptionDraft(BaseModel):
    """A medication the transcript shows was prescribed, but without every required detail."""

    medication_name: str = Field(min_length=1, max_length=200)
    dose: str | None = Field(default=None, max_length=100)
    route: str | None = Field(default=None, max_length=50)
    frequency: str | None = Field(default=None, max_length=100)
    instructions: str | None = Field(default=None, max_length=5000)
    duration_days: int | None = Field(default=None, ge=1, le=3650)

    def missing_fields(self) -> list[str]:
        return [name for name in ("dose", "route", "frequency") if not (getattr(self, name) or "").strip()]


class ScribeLabOrderDraft(BaseModel):
    test_name: str = Field(min_length=1, max_length=200)
    priority: str = Field(default="routine", pattern="^(routine|urgent|stat)$")
    indication: str | None = Field(default=None, max_length=2000)
    instructions: str | None = Field(default=None, max_length=5000)


class ScribeDraftBundle(BaseModel):
    model_name: str = Field(min_length=1, max_length=100)
    model_version: str | None = Field(default=None, max_length=100)
    note: ScribeNoteDraft | None = None
    prescriptions: list[ScribePrescriptionDraft] = Field(default_factory=list, max_length=20)
    incomplete_prescriptions: list[ScribeIncompletePrescriptionDraft] = Field(default_factory=list, max_length=20)
    lab_orders: list[ScribeLabOrderDraft] = Field(default_factory=list, max_length=20)


class ScribeDraftResult(BaseModel):
    session_id: UUID
    generation_status: str
    suggestion_ids: list[UUID]
    generated_at: datetime
