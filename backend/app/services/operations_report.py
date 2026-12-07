"""Clinic operations report for the owner dashboard: wait times, no-shows and
utilization (SRS FR-46).

The queries live in ``app.api.clinic_reports``; this module only does the
arithmetic, so it can be unit tested without a database.

Definitions
-----------
* Wait time: from when the patient was due to be seen -- their appointment
  time, or their check-in if they arrived late -- until the doctor started the
  consultation. Early arrivals are not counted as waiting. Walk-ins (no
  appointment) wait from check-in. Waits over 8 hours are treated as data
  errors and left out.
* No-show rate: no-shows / (attended + no-shows), for appointments that have
  already happened. Cancelled appointments are reported separately.
* Utilization: booked doctor time / available doctor time. Available time is
  each doctor's weekly availability, limited to clinic opening hours, for every
  day in the period. "Seen" utilization counts only attended appointments.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from statistics import median
from uuid import UUID

ATTENDED = {"arrived", "in_room", "in_progress", "completed"}
NO_SHOW = {"no_show"}
CANCELLED = {"cancelled"}
IGNORED = {"void"}
MAX_PLAUSIBLE_WAIT = timedelta(hours=8)
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@dataclass(frozen=True)
class AppointmentRow:
    id: UUID
    doctor_id: UUID | None
    starts_at: datetime
    ends_at: datetime
    status: str


@dataclass(frozen=True)
class VisitRow:
    doctor_id: UUID | None
    arrived_at: datetime
    scheduled_at: datetime | None
    in_room_at: datetime | None
    consultation_started_at: datetime | None


@dataclass(frozen=True)
class AvailabilityRow:
    doctor_id: UUID
    weekday: int
    starts_at: time
    ends_at: time
    effective_from: date
    effective_to: date | None


def _minutes(delta: timedelta) -> float:
    return delta.total_seconds() / 60


def _round(value: float | None, places: int = 1) -> float | None:
    return None if value is None else round(value, places)


def _rate(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def _percentile(values: list[float], share: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(share * (len(ordered) - 1))))
    return ordered[index]


def _merge(intervals: list[tuple[int, int]]) -> int:
    """Total minutes covered by possibly overlapping (start, end) minute ranges."""
    total, current_start, current_end = 0, None, None
    for start, end in sorted(item for item in intervals if item[1] > item[0]):
        if current_end is None or start > current_end:
            if current_end is not None:
                total += current_end - current_start
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    if current_end is not None:
        total += current_end - current_start
    return total


def _clock(value: time) -> int:
    return value.hour * 60 + value.minute


def available_minutes(
    rules: list[AvailabilityRow],
    business_hours: dict[int, tuple[time, time] | None],
    start: date,
    end: date,
) -> dict[UUID, dict[int, int]]:
    """Available minutes per doctor per weekday over ``start``..``end`` inclusive."""
    result: dict[UUID, dict[int, int]] = {}
    by_doctor_weekday: dict[tuple[UUID, int], list[AvailabilityRow]] = {}
    for rule in rules:
        by_doctor_weekday.setdefault((rule.doctor_id, rule.weekday), []).append(rule)
    day = start
    while day <= end:
        hours = business_hours.get(day.weekday())
        if hours is not None:
            opens, closes = _clock(hours[0]), _clock(hours[1])
            for (doctor_id, weekday), items in by_doctor_weekday.items():
                if weekday != day.weekday():
                    continue
                intervals = [
                    (max(_clock(rule.starts_at), opens), min(_clock(rule.ends_at), closes))
                    for rule in items
                    if rule.effective_from <= day and (rule.effective_to is None or rule.effective_to >= day)
                ]
                minutes = _merge(intervals)
                if minutes:
                    per_day = result.setdefault(doctor_id, {})
                    per_day[weekday] = per_day.get(weekday, 0) + minutes
        day += timedelta(days=1)
    return result


def wait_minutes(visit: VisitRow) -> float | None:
    if visit.consultation_started_at is None:
        return None
    due = max(visit.arrived_at, visit.scheduled_at) if visit.scheduled_at else visit.arrived_at
    wait = visit.consultation_started_at - due
    if wait > MAX_PLAUSIBLE_WAIT:
        return None
    return max(0.0, _minutes(wait))


def build_operations_report(
    *,
    appointments: list[AppointmentRow],
    visits: list[VisitRow],
    availability: list[AvailabilityRow],
    business_hours: dict[int, tuple[time, time] | None],
    doctors: dict[UUID, str],
    start: date,
    end: date,
    zone,
) -> dict:
    """``appointments`` and ``visits`` must already be limited to the period."""
    local = lambda moment: moment.astimezone(zone)  # noqa: E731

    def doctor_row(doctor_id):
        return {"doctor_id": doctor_id, "doctor_name": doctors.get(doctor_id, "No doctor recorded"),
                "appointments": 0, "attended": 0, "no_shows": 0, "cancelled": 0,
                "waits": [], "available_minutes": 0, "booked_minutes": 0.0, "seen_minutes": 0.0}

    by_doctor = {doctor_id: doctor_row(doctor_id) for doctor_id in doctors}
    by_month: dict[str, dict] = {}
    by_weekday = [{"weekday": name, "available_minutes": 0, "booked_minutes": 0.0, "seen_minutes": 0.0}
                  for name in WEEKDAYS]
    counts = {"appointments": 0, "attended": 0, "no_shows": 0, "cancelled": 0, "upcoming": 0}

    def month(moment: datetime) -> dict:
        key = f"{local(moment).year:04d}-{local(moment).month:02d}"
        return by_month.setdefault(key, {"month": key, "attended": 0, "no_shows": 0, "waits": []})

    for appointment in appointments:
        status = (appointment.status or "").casefold()
        if status in IGNORED:
            continue
        counts["appointments"] += 1
        row = by_doctor.setdefault(appointment.doctor_id, doctor_row(appointment.doctor_id))
        row["appointments"] += 1
        weekday = local(appointment.starts_at).weekday()
        length = max(0.0, _minutes(appointment.ends_at - appointment.starts_at))
        if status in CANCELLED:
            counts["cancelled"] += 1
            row["cancelled"] += 1
            continue
        row["booked_minutes"] += length
        by_weekday[weekday]["booked_minutes"] += length
        if status in ATTENDED:
            counts["attended"] += 1
            row["attended"] += 1
            row["seen_minutes"] += length
            by_weekday[weekday]["seen_minutes"] += length
            month(appointment.starts_at)["attended"] += 1
        elif status in NO_SHOW:
            counts["no_shows"] += 1
            row["no_shows"] += 1
            month(appointment.starts_at)["no_shows"] += 1
        else:
            counts["upcoming"] += 1

    waits, room_waits = [], []
    for visit in visits:
        wait = wait_minutes(visit)
        if visit.in_room_at is not None and visit.in_room_at >= visit.arrived_at:
            room_waits.append(_minutes(visit.in_room_at - visit.arrived_at))
        if wait is None:
            continue
        waits.append(wait)
        by_doctor.setdefault(visit.doctor_id, doctor_row(visit.doctor_id))["waits"].append(wait)
        month(visit.arrived_at)["waits"].append(wait)

    capacity = available_minutes(availability, business_hours, start, end)
    total_available = 0
    for doctor_id, per_weekday in capacity.items():
        minutes = sum(per_weekday.values())
        total_available += minutes
        by_doctor.setdefault(doctor_id, doctor_row(doctor_id))["available_minutes"] += minutes
        for weekday, value in per_weekday.items():
            by_weekday[weekday]["available_minutes"] += value

    booked = sum(row["booked_minutes"] for row in by_doctor.values())
    seen = sum(row["seen_minutes"] for row in by_doctor.values())
    finished = counts["attended"] + counts["no_shows"]

    doctor_rows = []
    for row in by_doctor.values():
        if not (row["appointments"] or row["available_minutes"] or row["waits"]):
            continue
        done = row["attended"] + row["no_shows"]
        doctor_rows.append({
            "doctor_id": row["doctor_id"], "doctor_name": row["doctor_name"],
            "appointments": row["appointments"], "attended": row["attended"], "no_shows": row["no_shows"],
            "cancelled": row["cancelled"], "no_show_rate": _rate(row["no_shows"], done),
            "average_wait_minutes": _round(sum(row["waits"]) / len(row["waits"])) if row["waits"] else None,
            "available_hours": _round(row["available_minutes"] / 60),
            "booked_hours": _round(row["booked_minutes"] / 60),
            "utilization": _rate(row["booked_minutes"], row["available_minutes"]),
            "seen_utilization": _rate(row["seen_minutes"], row["available_minutes"]),
        })
    doctor_rows.sort(key=lambda item: item["doctor_name"])

    months = []
    for key in sorted(by_month):
        item = by_month[key]
        done = item["attended"] + item["no_shows"]
        months.append({
            "month": key, "attended": item["attended"], "no_shows": item["no_shows"],
            "no_show_rate": _rate(item["no_shows"], done),
            "average_wait_minutes": _round(sum(item["waits"]) / len(item["waits"])) if item["waits"] else None,
        })

    return {
        "wait_times": {
            "visits_measured": len(waits),
            "average_minutes": _round(sum(waits) / len(waits)) if waits else None,
            "median_minutes": _round(median(waits)) if waits else None,
            "p90_minutes": _round(_percentile(waits, 0.9)),
            "waited_over_30_minutes": sum(1 for wait in waits if wait > 30),
            "average_check_in_to_room_minutes": _round(sum(room_waits) / len(room_waits)) if room_waits else None,
        },
        "attendance": {
            **counts,
            "no_show_rate": _rate(counts["no_shows"], finished),
            "cancellation_rate": _rate(counts["cancelled"], counts["appointments"]),
        },
        "utilization": {
            "available_hours": _round(total_available / 60),
            "booked_hours": _round(booked / 60),
            "seen_hours": _round(seen / 60),
            "utilization": _rate(booked, total_available),
            "seen_utilization": _rate(seen, total_available),
        },
        "by_doctor": doctor_rows,
        "by_month": months,
        "by_weekday": [{
            "weekday": item["weekday"],
            "available_hours": _round(item["available_minutes"] / 60),
            "booked_hours": _round(item["booked_minutes"] / 60),
            "utilization": _rate(item["booked_minutes"], item["available_minutes"]),
        } for item in by_weekday],
    }
