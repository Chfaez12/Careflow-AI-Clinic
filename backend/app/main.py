import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.audit_log import router as audit_log_router
from app.api.billing_portal import router as billing_portal_router
from app.api.care_team import router as care_team_router
from app.api.clinic_members import router as clinic_members_router
from app.api.clinic_messages import router as clinic_messages_router
from app.api.message_realtime import router as message_realtime_router
from app.api.clinic_setup import router as clinic_setup_router
from app.api.doctor_portal import router as doctor_portal_router
from app.api.visit_scribe_ingest import router as visit_scribe_ingest_router
from app.api.patient_imports import router as patient_imports_router
from app.api.patient_portal import router as patient_portal_router
from app.api.nurse_portal import router as nurse_portal_router
from app.api.notifications import platform_router as platform_notifications_router, router as notifications_router
from app.api.patients import router as patients_router
from app.api.platform_admin import router as platform_admin_router
from app.api.platform_subscriptions import router as platform_subscriptions_router
from app.api.receptionist_portal import router as receptionist_portal_router
from app.api.scheduling import router as scheduling_router
from app.api.subscriptions import router as subscriptions_router
from app.core.config import settings
from app.middleware.request_timing import RequestTimingMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.services.appointment_outcomes import run_appointment_outcome_sweeper


@asynccontextmanager
async def lifespan(_: FastAPI):
    outcome_task = asyncio.create_task(run_appointment_outcome_sweeper())
    try:
        yield
    finally:
        outcome_task.cancel()
        with suppress(asyncio.CancelledError):
            await outcome_task


app = FastAPI(title=settings.app_name, lifespan=lifespan)

allowed_origins = {
    origin.strip().rstrip("/")
    for origin in settings.cors_origins.split(",")
    if origin.strip()
}
if settings.frontend_url.strip():
    allowed_origins.add(settings.frontend_url.strip().rstrip("/"))

app.include_router(auth_router)
app.include_router(audit_log_router)
app.include_router(clinic_members_router)
app.include_router(clinic_messages_router)
app.include_router(message_realtime_router)
app.include_router(clinic_setup_router)
app.include_router(patient_imports_router)
app.include_router(scheduling_router)
app.include_router(doctor_portal_router)
app.include_router(visit_scribe_ingest_router)
app.include_router(care_team_router)
app.include_router(patient_portal_router)
app.include_router(patients_router)
app.include_router(nurse_portal_router)
app.include_router(notifications_router)
app.include_router(platform_notifications_router)
app.include_router(billing_portal_router)
app.include_router(receptionist_portal_router)
app.include_router(platform_admin_router)
app.include_router(platform_subscriptions_router)
app.include_router(subscriptions_router)

# Wrap the whole app so CORS headers are also attached to unhandled 500 errors.
# Otherwise the browser hides the actual backend error behind a CORS message.
app = CORSMiddleware(
    app=SecurityHeadersMiddleware(RequestTimingMiddleware(app)),
    allow_origins=sorted(allowed_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Bootstrap-Key", "Idempotency-Key"],
)

