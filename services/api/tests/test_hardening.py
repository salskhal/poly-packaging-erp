"""Regression tests for the defects found by the independent M1 validation:
runtime-role startup guard, TEMPORARY revoked, login failure window, session
superseded on re-login, demo-password handling, workbook extra cells and
threshold derivation from the business rules."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.clock import FixedClock, get_clock
from app.core.db_guard import privilege_violations
from app.core.security import verify_password
from seed.synthetic import SyntheticSeedError, rotate_demo_passwords, validate_demo_password
from seed.workbook import WorkbookValidationError, parse_approval_thresholds, read_workbook
from tests.conftest import SETTINGS, TEST_PW, TEST_USER, q, requires_workbook
from tests.test_importer import _corrupt_copy

# ---- Database privileges ----

def test_runtime_role_passes_startup_guard(migrated, app_engine) -> None:
    assert privilege_violations(app_engine) == []


def test_owner_role_is_refused_by_startup_guard(migrated, owner_engine) -> None:
    problems = privilege_violations(owner_engine)
    assert any("audit_events" in p for p in problems)


def test_runtime_role_cannot_create_temporary_tables(migrated, app_engine) -> None:
    with app_engine.connect() as c:
        assert c.execute(text("SELECT has_database_privilege(current_user, current_database(), "
                              "'TEMPORARY')")).scalar() is False


# ---- Login hardening ----

def test_old_failures_expire_after_the_lockout_window(client: TestClient, fixture_user) -> None:
    clock = FixedClock(datetime(2026, 12, 5, 8, 0, tzinfo=UTC))
    client.app.dependency_overrides[get_clock] = lambda: clock
    for _ in range(SETTINGS.login_max_failed_attempts - 1):
        assert client.post("/api/auth/login", json={"username": TEST_USER, "password": "wrong-pass-123"},
                           headers={"Origin": SETTINGS.allowed_origin_list[0]}).status_code == 401
    clock.advance(minutes=SETTINGS.login_lockout_minutes + 1)
    # One more failure after the window must not lock (the old count expired) ...
    assert client.post("/api/auth/login", json={"username": TEST_USER, "password": "wrong-pass-123"},
                       headers={"Origin": SETTINGS.allowed_origin_list[0]}).status_code == 401
    # ... so the correct password still works.
    assert client.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PW},
                       headers={"Origin": SETTINGS.allowed_origin_list[0]}).status_code == 200


def test_new_login_revokes_the_presented_session(client: TestClient, fixture_user, owner_engine) -> None:
    origin = {"Origin": SETTINGS.allowed_origin_list[0]}
    assert client.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PW},
                       headers=origin).status_code == 200
    first = client.cookies.get(SETTINGS.session_cookie_name)
    assert client.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PW},
                       headers=origin).status_code == 200
    assert client.cookies.get(SETTINGS.session_cookie_name) != first
    assert q(owner_engine, "SELECT count(*) FROM user_sessions s JOIN user_accounts a USING (user_id) "
             "WHERE a.employee_id=:e AND s.revoked_reason='superseded_by_login'", e=fixture_user)[0][0] == 1
    client.cookies.clear()
    client.cookies.set(SETTINGS.session_cookie_name, first)
    assert client.get("/api/auth/me").status_code == 401


# ---- Demo passwords ----

@pytest.mark.parametrize("value", [None, "", "short-pw", "Demo-Only-Passw0rd!", "change-me"])
def test_unsafe_demo_passwords_rejected(value) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(SyntheticSeedError):
        validate_demo_password(value)


def test_rotate_demo_passwords(seeded, owner_engine) -> None:
    new_pw = "Rotation-Test-Only-9137"
    with Session(owner_engine) as s, s.begin():
        try:
            assert rotate_demo_passwords(s, demo_password=new_pw, app_env="development") == 6
            hashes = s.execute(text("SELECT record_source, password_hash FROM user_accounts")).all()
            assert all(verify_password(new_pw, h) for src, h in hashes if src == "synthetic_supplement")
            assert s.execute(text("SELECT count(*) FROM user_sessions s JOIN user_accounts a USING "
                                  "(user_id) WHERE a.record_source='synthetic_supplement' AND "
                                  "s.revoked_at IS NULL")).scalar() == 0
        finally:
            s.rollback()  # never leave the test database with a different password
    with Session(owner_engine) as s, pytest.raises(SyntheticSeedError):
        rotate_demo_passwords(s, demo_password=new_pw, app_env="production")


# ---- Workbook ----

@requires_workbook
def test_data_outside_expected_columns_rejected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = _corrupt_copy(tmp_path, lambda wb: wb["Vendors"].cell(2, 20, "stray note"))
    with pytest.raises(WorkbookValidationError) as exc:
        read_workbook(path)
    assert any("outside the expected columns" in e for e in exc.value.errors)


def _rules(br01: str, br02: str, br03: str, br03_behaviour: str = "Senior approval required") -> dict:
    return {"BR01": {"Condition": br01, "Expected_Behaviour": "Finance approval"},
            "BR02": {"Condition": br02, "Expected_Behaviour": "Finance approval"},
            "BR03": {"Condition": br03, "Expected_Behaviour": br03_behaviour}}


def test_thresholds_parsed_from_rule_text() -> None:
    got = parse_approval_thresholds(_rules("Total > AED 25,000", "AED 25,000 < Total <= AED 100,000",
                                           "Total > AED 100,000"))
    assert got == {"DEPT_MANAGER": Decimal("0"), "FINANCE_MANAGER": Decimal("25000"),
                   "SENIOR_APPROVER": Decimal("100000")}


@pytest.mark.parametrize("rules", [
    _rules("Total > AED 30,000", "AED 25,000 < Total <= AED 100,000", "Total > AED 100,000"),
    _rules("Total > AED 25,000", "AED 25,000 < Total", "Total > AED 100,000"),
    _rules("Total > AED 25,000", "AED 25,000 < Total <= AED 100,000", "Total > AED 100,000",
           "Finance approval only"),
    {"BR01": {"Condition": "Total > AED 25,000"}},
])
def test_inconsistent_threshold_rules_rejected(rules) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        parse_approval_thresholds(rules)


@requires_workbook
def test_approval_policies_match_parsed_rules(seeded, owner_engine) -> None:
    from tests.conftest import WORKBOOK
    parsed = read_workbook(WORKBOOK).approval_thresholds
    rows = dict(q(owner_engine, "SELECT approval_level, threshold_exclusive_aed FROM approval_policies"))
    assert rows == parsed
