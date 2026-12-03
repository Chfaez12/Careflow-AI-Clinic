from app.models.base import Base
from app.models.clinic import Clinic
from app.models.clinic_subscription import ClinicSubscription
from app.models.stripe_webhook_event import StripeWebhookEvent
from app.models.staff_member import StaffMember
from app.models.patient import Patient
from app.models.audit_event import AuditEvent
from app.models.appointment import Appointment
from app.models.care_team_assignment import CareTeamAssignment
from app.models.allergy import Allergy
from app.models.medication import Medication
from app.models.message import Message
from app.models.visit import Visit
from app.models.clinical_note import ClinicalNote
from app.models.order import Order
from app.models.claim import Claim
from app.models.claim_payment import ClaimPayment
from app.models.notification import Notification
from app.models.ai_suggestion import AISuggestion
from app.models.outbox_event import OutboxEvent
# Register Supabase's Auth table stub before the public profile foreign key.
from app.models.auth_user_reference import auth_users_table
from app.models.user import UserProfile
from app.models.clinic_membership import ClinicMembership
from app.models.patient_vital import PatientVital
from app.models.medical_condition import MedicalCondition
from app.models.clinic_business_hour import ClinicBusinessHour
from app.models.clinic_room import ClinicRoom
from app.models.doctor_availability import DoctorAvailability
from app.models.patient_import_job import PatientImportJob
from app.models.patient_import_error import PatientImportError
from app.models.visit_scribe_session import VisitScribeSession, VisitTranscriptSegment
from app.models.platform_audit_event import PlatformAuditEvent
from app.models.platform_announcement import PlatformAnnouncement

__all__ = ["Base", "Clinic", "ClinicSubscription", "StripeWebhookEvent", "StaffMember", "Patient", "AuditEvent", "Appointment",
"CareTeamAssignment", "Allergy", "Medication", "Message", "Visit", "ClinicalNote",
"Order", "Claim", "ClaimPayment", "Notification", "AISuggestion", "OutboxEvent", "UserProfile", "ClinicMembership", "PatientVital", "MedicalCondition",
"ClinicBusinessHour", "ClinicRoom", "DoctorAvailability", "PatientImportJob", "PatientImportError"]
__all__ += ["VisitScribeSession", "VisitTranscriptSegment"]
__all__ += ["PlatformAuditEvent", "PlatformAnnouncement"]
