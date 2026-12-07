"""require_clinic_role: tenant isolation, role checks, suspension and subscriptions."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.dependencies.auth import AuthContext, require_clinic_role, require_platform_admin


class FakeQuery:
    def __init__(self, row):
        self.row = row

    def outerjoin(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def one_or_none(self):
        return self.row


class FakeDB:
    def __init__(self, row):
        self.row = row

    def query(self, *args):
        return FakeQuery(self.row)


CLINIC_A, CLINIC_B = uuid4(), uuid4()


def clinic(clinic_id=CLINIC_A, active=True, suspended=False):
    return SimpleNamespace(id=clinic_id, is_active=active, deleted_at=None,
                           suspended_at=datetime.now(timezone.utc) if suspended else None)


def active_subscription():
    return SimpleNamespace(status="active", stripe_subscription_id="sub_1",
                           current_period_end=datetime.now(timezone.utc) + timedelta(days=20))


def context(role="doctor", clinic_id=CLINIC_A, status="active", super_admin=False, row=None):
    membership = SimpleNamespace(clinic_id=clinic_id, role=role, status=status)
    user = SimpleNamespace(id=uuid4(), is_super_admin=super_admin)
    db = FakeDB(row if row is not None else (clinic(), active_subscription()))
    return AuthContext(user=user, memberships=[membership], db=db, access_token="t")


def check(roles, clinic_id, ctx, **kwargs):
    return require_clinic_role(*roles, **kwargs)(clinic_id=clinic_id, context=ctx)


def test_member_with_the_right_role_gets_in():
    ctx = context("doctor")
    assert check(("doctor",), CLINIC_A, ctx) is ctx


def test_member_of_another_clinic_is_refused():
    ctx = context("clinic_admin", clinic_id=CLINIC_B, row=(clinic(CLINIC_A), active_subscription()))
    with pytest.raises(HTTPException) as error:
        check(("clinic_admin",), CLINIC_A, ctx)
    assert error.value.status_code == 403


def test_wrong_role_is_refused():
    with pytest.raises(HTTPException) as error:
        check(("billing_staff",), CLINIC_A, context("receptionist"))
    assert error.value.status_code == 403


def test_invited_or_suspended_membership_is_refused():
    for status in ("invited", "suspended"):
        with pytest.raises(HTTPException):
            check(("doctor",), CLINIC_A, context("doctor", status=status))


def test_suspended_clinic_blocks_everyone():
    ctx = context("clinic_admin", row=(clinic(suspended=True), active_subscription()))
    with pytest.raises(HTTPException) as error:
        check(("clinic_admin",), CLINIC_A, ctx)
    assert error.value.status_code == 403
    assert error.value.detail["code"] == "clinic_suspended"


def test_unknown_or_inactive_clinic_is_not_found():
    with pytest.raises(HTTPException) as error:
        check(("doctor",), CLINIC_A, context("doctor", row=(None, None)))
    assert error.value.status_code == 404
    with pytest.raises(HTTPException):
        check(("doctor",), CLINIC_A, context("doctor", row=(clinic(active=False), active_subscription())))


def test_subscription_required_unless_waived():
    ctx = context("clinic_admin", row=(clinic(), None))
    with pytest.raises(HTTPException) as error:
        check(("clinic_admin",), CLINIC_A, ctx)
    assert error.value.status_code == 402
    assert check(("clinic_admin",), CLINIC_A, ctx, subscription_required=False) is ctx


def test_platform_admin_dependency():
    with pytest.raises(HTTPException):
        require_platform_admin(context("clinic_admin"))
    owner = context(super_admin=True)
    assert require_platform_admin(owner) is owner
