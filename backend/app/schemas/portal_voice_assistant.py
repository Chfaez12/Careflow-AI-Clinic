from typing import Literal

from pydantic import BaseModel, Field, field_validator


class PortalAssistantRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def message_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be blank.")
        return value


class PortalAssistantResponse(BaseModel):
    response: str
    action: Literal["none", "book_appointment", "view_appointments", "contact_care_team"] = "none"
    urgency: Literal["routine", "urgent", "emergency"] = "routine"
