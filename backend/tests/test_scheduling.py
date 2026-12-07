"""Booking rules: business hours, doctor availability and double-booking."""

from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException

from app.services.scheduling_service import booking_fingerprint, validate_booking

ZONE = ZoneInfo("Asia/Karachi")
CLINIC = SimpleNamespace(id=uuid4(), timezone="Asia/Karachi")
DOCTOR, PATIENT = uuid4(), uuid4()
MONDAY = datetime(2026, 12, 7, tzinfo=ZONE)  # a Monday


class FakeSetup:
    def __init__(self, *, closed=False, overlap=False, availability=((time(9), time(13)),)):
        self.closed, self.overlap, self.availability = closed, overlap, availability
        self.overlap_calls = []

    def get_business_hour(self, clinic_id, weekday):
        return SimpleNamespace(is_closed=self.closed, opens_at=time(9), closes_at=time(17))

    def list_availability_for_date(self, clinic_id, staff_member_id, day):
        return [SimpleNamespace(starts_at=start, ends_at=end) for start, end in self.availability]

    def get_room(self, clinic_id, room_id):
        return None

    def overlaps(self, clinic_id, starts_at, ends_at, **kwargs):
        self.overlap_calls.append(kwargs)
        return self.overlap


def book(setup, start_hour=10, minutes=30, staff=DOCTOR, **kwargs):
    starts = MONDAY.replace(hour=start_hour)
    validate_booking(setup, CLINIC, starts_at=starts, ends_at=starts + timedelta(minutes=minutes),
                     staff_member_id=staff, patient_id=PATIENT, **kwargs)


def test_valid_booking_passes_and_checks_doctor_patient_overlap():
    setup = FakeSetup()
    book(setup)
    assert setup.overlap_calls[0]["staff_member_id"] == DOCTOR
    assert setup.overlap_calls[0]["patient_id"] == PATIENT


def test_double_booking_is_refused():
    with pytest.raises(HTTPException) as error:
        book(FakeSetup(overlap=True))
    assert error.value.status_code == 409


def test_outside_business_hours_or_closed_day():
    with pytest.raises(HTTPException):
        book(FakeSetup(), start_hour=8)
    with pytest.raises(HTTPException):
        book(FakeSetup(closed=True))


def test_doctor_must_be_available():
    with pytest.raises(HTTPException) as error:
        book(FakeSetup(), start_hour=14)
    assert "not available" in error.value.detail


def test_times_need_offsets_and_positive_length():
    with pytest.raises(HTTPException):
        validate_booking(FakeSetup(), CLINIC, starts_at=datetime(2026, 12, 7, 10), ends_at=datetime(2026, 12, 7, 11),
                         staff_member_id=DOCTOR, patient_id=PATIENT)
    with pytest.raises(HTTPException):
        book(FakeSetup(), minutes=0)


def test_missing_room_is_refused():
    with pytest.raises(HTTPException) as error:
        book(FakeSetup(), room_id=uuid4())
    assert error.value.status_code == 404


def test_booking_fingerprint_changes_with_the_request():
    starts = datetime(2026, 12, 7, 5, tzinfo=timezone.utc)
    base = dict(patient_id=PATIENT, starts_at=starts, ends_at=starts + timedelta(minutes=30),
                assigned_staff_id=DOCTOR, room_id=None, reason="Follow-up")
    assert booking_fingerprint(**base) == booking_fingerprint(**base)
    assert booking_fingerprint(**base) != booking_fingerprint(**{**base, "reason": "New issue"})
