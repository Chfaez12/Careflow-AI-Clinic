from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.services.operations_report import (
    AppointmentRow,
    AvailabilityRow,
    VisitRow,
    available_minutes,
    build_operations_report,
    wait_minutes,
)

ZONE = ZoneInfo("Asia/Karachi")
DOC_A, DOC_B = uuid4(), uuid4()
DOCTORS = {DOC_A: "Dr Ayesha", DOC_B: "Dr Bilal"}
MON = date(2026, 12, 7)  # Monday
OPEN = {weekday: (time(9), time(17)) for weekday in range(5)} | {5: None, 6: None}


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ZONE)


def appt(status, doctor=DOC_A, day=MON, hour=10, length=30):
    starts = at(day, hour)
    return AppointmentRow(id=uuid4(), doctor_id=doctor, starts_at=starts, ends_at=starts + timedelta(minutes=length), status=status)


def rule(doctor=DOC_A, weekday=0, start=9, end=13, effective_from=date(2026, 1, 1), effective_to=None):
    return AvailabilityRow(doctor_id=doctor, weekday=weekday, starts_at=time(start), ends_at=time(end),
                           effective_from=effective_from, effective_to=effective_to)


def report(appointments=(), visits=(), availability=(), start=MON, end=MON):
    return build_operations_report(appointments=list(appointments), visits=list(visits), availability=list(availability),
                                   business_hours=OPEN, doctors=DOCTORS, start=start, end=end, zone=ZONE)


# ---------------------------------------------------------------- wait times

def test_wait_counts_from_appointment_time_not_early_arrival():
    visit = VisitRow(DOC_A, arrived_at=at(MON, 9, 30), scheduled_at=at(MON, 10), in_room_at=None,
                     consultation_started_at=at(MON, 10, 20))
    assert wait_minutes(visit) == 20


def test_late_arrival_waits_from_check_in():
    visit = VisitRow(DOC_A, arrived_at=at(MON, 10, 15), scheduled_at=at(MON, 10), in_room_at=None,
                     consultation_started_at=at(MON, 10, 25))
    assert wait_minutes(visit) == 10


def test_seen_early_counts_as_zero_and_unstarted_or_absurd_visits_are_skipped():
    early = VisitRow(DOC_A, at(MON, 9, 40), at(MON, 10), None, at(MON, 9, 50))
    assert wait_minutes(early) == 0
    assert wait_minutes(VisitRow(DOC_A, at(MON, 10), at(MON, 10), None, None)) is None
    assert wait_minutes(VisitRow(DOC_A, at(MON, 8), None, None, at(MON, 17, 30))) is None  # over 8 hours


def test_wait_summary_and_room_time():
    visits = [
        VisitRow(DOC_A, at(MON, 10), at(MON, 10), at(MON, 10, 5), at(MON, 10, 10)),
        VisitRow(DOC_A, at(MON, 11), at(MON, 11), at(MON, 11, 15), at(MON, 11, 40)),
        VisitRow(DOC_B, at(MON, 12), None, None, at(MON, 12, 30)),
    ]
    waits = report(visits=visits)["wait_times"]
    assert waits["visits_measured"] == 3
    assert waits["average_minutes"] == 26.7
    assert waits["median_minutes"] == 30
    assert waits["waited_over_30_minutes"] == 1
    assert waits["average_check_in_to_room_minutes"] == 10


# ---------------------------------------------------------------- attendance

def test_no_show_rate_ignores_upcoming_and_cancelled():
    result = report([appt("completed"), appt("completed"), appt("arrived"), appt("no_show"),
                     appt("cancelled"), appt("scheduled"), appt("void")])
    attendance = result["attendance"]
    assert attendance["appointments"] == 6  # void left out
    assert attendance["attended"] == 3 and attendance["no_shows"] == 1 and attendance["upcoming"] == 1
    assert attendance["no_show_rate"] == 0.25
    assert attendance["cancellation_rate"] == round(1 / 6, 4)


def test_empty_period_has_no_rates():
    result = report()
    assert result["attendance"]["no_show_rate"] is None
    assert result["utilization"]["utilization"] is None
    assert result["wait_times"]["average_minutes"] is None


# ---------------------------------------------------------------- utilization

def test_available_time_respects_business_hours_and_overlaps():
    rules = [rule(start=8, end=12), rule(start=11, end=14)]  # overlap, and starts before opening
    assert available_minutes(rules, OPEN, MON, MON) == {DOC_A: {0: (14 - 9) * 60}}


def test_closed_days_and_expired_rules_give_no_time():
    rules = [rule(weekday=5), rule(weekday=0, effective_to=MON - timedelta(days=1))]
    assert available_minutes(rules, OPEN, MON, MON + timedelta(days=6)) == {}


def test_utilization_by_doctor_and_weekday():
    result = report(
        appointments=[appt("completed", length=60), appt("no_show", hour=11, length=60), appt("cancelled", hour=12, length=60)],
        availability=[rule(start=9, end=13)],
    )
    util = result["utilization"]
    assert util["available_hours"] == 4.0
    assert util["booked_hours"] == 2.0  # cancelled time does not count
    assert util["seen_hours"] == 1.0
    assert util["utilization"] == 0.5 and util["seen_utilization"] == 0.25
    doctor = next(row for row in result["by_doctor"] if row["doctor_id"] == DOC_A)
    assert doctor["utilization"] == 0.5 and doctor["no_show_rate"] == 0.5
    monday = result["by_weekday"][0]
    assert monday["weekday"] == "Mon" and monday["utilization"] == 0.5


def test_multi_week_period_counts_each_day():
    result = report(availability=[rule(start=9, end=10)], start=MON, end=MON + timedelta(days=13))
    assert result["utilization"]["available_hours"] == 2.0  # two Mondays


def test_months_use_clinic_time_zone():
    # 23:30 UTC on 30 Nov is 04:30 on 1 Dec in Karachi.
    late = AppointmentRow(uuid4(), DOC_A, datetime(2026, 11, 30, 23, 30, tzinfo=timezone.utc),
                          datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc), "no_show")
    assert [row["month"] for row in report([late], start=date(2026, 11, 1), end=date(2026, 12, 31))["by_month"]] == ["2026-12"]
