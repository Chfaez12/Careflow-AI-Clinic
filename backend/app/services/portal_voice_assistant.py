from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.models.appointment import Appointment
from app.schemas.portal_voice_assistant import PortalAssistantResponse


EMERGENCY_TERMS = (
    "chest pain", "can't breathe", "cannot breathe", "difficulty breathing",
    "unconscious", "severe bleeding", "overdose", "stroke", "seizure",
    "anaphylaxis", "suicid",
)
CLINICAL_TERMS = (
    "diagnose", "symptom", "medicine", "medication", "dose", "dosage",
    "side effect", "dizzy", "dizziness", "dazy", "pain", "treatment",
    "prescription", "allergy",
)


def respond_to_patient(
    message: str,
    appointments: list[Appointment],
    clinic_timezone: str = "UTC",
) -> PortalAssistantResponse:
    text = " ".join(message.casefold().split())

    if any(term in text for term in EMERGENCY_TERMS):
        return PortalAssistantResponse(
            response=(
                "This may be an emergency. Please contact your local emergency service now. "
                "Do not wait for a reply in this app."
            ),
            urgency="emergency",
        )

    if any(term in text for term in CLINICAL_TERMS):
        return PortalAssistantResponse(
            response=(
                "I can’t assess symptoms or provide medical or medication advice. "
                "I can help you contact your care team so a clinician can respond."
            ),
            action="contact_care_team",
            urgency="urgent" if any(term in text for term in ("side effect", "dizzy", "dizziness", "dazy", "pain")) else "routine",
        )

    if any(term in text for term in ("book", "schedule", "make an appointment", "new appointment")):
        return PortalAssistantResponse(
            response="I can open appointment booking for you. Please review the doctor and time before confirming.",
            action="book_appointment",
        )

    if any(term in text for term in ("reschedule", "cancel my appointment", "change my appointment")):
        return PortalAssistantResponse(
            response="I can show your appointments so you can choose one to change or cancel.",
            action="view_appointments",
        )

    if any(term in text for term in ("appointment", "when is my", "next visit", "upcoming visit")):
        now = datetime.now(timezone.utc)
        upcoming = sorted(
            (
                appointment for appointment in appointments
                if appointment.starts_at >= now
                and appointment.status.casefold() not in {"cancelled", "completed", "no_show"}
            ),
            key=lambda appointment: appointment.starts_at,
        )
        if not upcoming:
            return PortalAssistantResponse(
                response="I don’t see an upcoming appointment. Would you like to open appointment booking?",
                action="book_appointment",
            )
        appointment = upcoming[0]
        try:
            local_zone = ZoneInfo(clinic_timezone)
        except ZoneInfoNotFoundError:
            local_zone = timezone.utc
        when = appointment.starts_at.astimezone(local_zone).strftime("%A, %B %d at %I:%M %p").replace(" 0", " ")
        return PortalAssistantResponse(response=f"Your next appointment is {when}.", action="view_appointments")

    if any(term in text for term in ("staff", "doctor", "nurse", "reception", "care team", "message")):
        return PortalAssistantResponse(
            response="I can open secure messages so you can contact your care team.",
            action="contact_care_team",
        )

    return PortalAssistantResponse(
        response=(
            "I can help with appointments or connect you to your care team. "
            "I can’t answer clinical questions. What would you like to do?"
        )
    )
