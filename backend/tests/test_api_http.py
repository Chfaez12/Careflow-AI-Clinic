"""HTTP-level checks that need no database: protected endpoints require a
session, and the new routes are wired up."""

import pytest
from fastapi.testclient import TestClient

from app.main import app

CLINIC = "00000000-0000-4000-8000-000000000001"


@pytest.fixture(scope="module")
def client():
    # No "with": the lifespan (background sweeper) does not start.
    return TestClient(app)


@pytest.mark.parametrize("path", [
    f"/auth/clinics/{CLINIC}/reports/revenue",
    f"/auth/clinics/{CLINIC}/reports/operations",
    f"/auth/clinics/{CLINIC}/members",
    f"/auth/clinics/{CLINIC}/messages/emergency/{CLINIC}",
    f"/auth/clinics/{CLINIC}/billing/claims",
    f"/auth/clinics/{CLINIC}/patients",
    "/auth/platform/users",
])
def test_staff_endpoints_need_a_session(client, path):
    response = client.get(path)
    assert response.status_code == 401


def test_report_and_on_call_routes_are_documented(client):
    paths = client.get("/openapi.json").json()["paths"]
    for path in ("/auth/clinics/{clinic_id}/reports/revenue", "/auth/clinics/{clinic_id}/reports/operations",
                 "/auth/clinics/{clinic_id}/members/{user_id}/on-call",
                 "/auth/clinics/{clinic_id}/messages/emergency/{message_id}",
                 "/auth/clinics/{clinic_id}/messages/emergency/{message_id}/acknowledge",
                 "/auth/clinics/{clinic_id}/messages/emergency/{message_id}/reply"):
        assert path in paths, path


def test_on_call_change_needs_a_session(client):
    response = client.put(f"/auth/clinics/{CLINIC}/members/{CLINIC}/on-call", json={"is_on_call": True})
    assert response.status_code == 401


def test_responses_carry_a_request_id(client):
    response = client.get(f"/auth/clinics/{CLINIC}/reports/revenue")
    assert response.headers.get("X-Request-ID")


def test_live_ticket_needs_a_session(client):
    assert client.post("/auth/live-ticket").status_code == 401


def test_health_needs_nothing(client):
    response = client.get("/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
