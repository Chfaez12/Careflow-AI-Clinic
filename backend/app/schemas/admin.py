from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class DeleteUserRequest(BaseModel):
    confirm_email: EmailStr


class DeleteClinicRequest(BaseModel):
    confirm_clinic_name: str = Field(min_length=2, max_length=150)


class ConfirmUserRequest(BaseModel):
    """Platform actions on an account must name its email, so the wrong user is never changed."""
    confirm_email: EmailStr
    reason: str | None = Field(default=None, max_length=500)


class ClinicFeaturesUpdate(BaseModel):
    ai_scribe_enabled: bool | None = None
    voice_assistant_enabled: bool | None = None


class ClinicTrialRequest(BaseModel):
    days: int = Field(ge=1, le=90)
    reason: str | None = Field(default=None, max_length=500)


class AnnouncementCreate(BaseModel):
    message: str = Field(min_length=3, max_length=500)
    level: Literal["info", "warning", "critical"] = "info"
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class ClinicSuspendRequest(BaseModel):
    confirm_clinic_name: str = Field(min_length=2, max_length=150)
    reason: str | None = Field(default=None, max_length=500)
