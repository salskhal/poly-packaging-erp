"""Authentication, sessions, CSRF and permission-foundation tests."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient

from app.api.deps import require_permission
from app.core.clock import FixedClock, get_clock
from app.core.permissions import ROLE_PERMISSIONS, Permission, permissions_for
from tests.conftest import DEMO_PASSWORD, SETTINGS, TEST_PW, TEST_USER, csrf_headers, login, q

DEMO_USERS = {
    "ravi@polypack.example": ("EMP001", "EMPLOYEE"),
    "nadia@polypack.example": ("EMP002", "EMPLOYEE"),
    "karan@polypack.example": ("EMP003", "MANAGER"),
    "laila@polypack.example": ("EMP004", "FINANCE"),
    "imran@polypack.example": ("EMP005", "ADMIN"),
    "meera@polypack.example": ("EMP006", "EMPLOYEE"),
}
@pytest.mark.parametrize("username", DEMO_USERS)
def test_all_demo_accounts_can_log_in(client: TestClient, username: str) -> None:
    r = login(client, username)
    assert r.status_code == 200, r.text
    user = r.json()["user"]
    assert (user["employee_id"], user["role"]) == DEMO_USERS[username]
    assert set(user["permissions"]) == {p.value for p in permissions_for(user["role"])}
    me = client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["user"]["employee_id"] == DEMO_USERS[username][0]


def test_session_cookie_flags(client: TestClient) -> None:
    r = login(client, "ravi@polypack.example")
    cookies = r.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith(f"{SETTINGS.session_cookie_name}="))
    csrf = next(c for c in cookies if c.startswith(f"{SETTINGS.csrf_cookie_name}="))
    assert "HttpOnly" in session and "SameSite=lax" in session and "Path=/" in session
    assert "HttpOnly" not in csrf
    assert r.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("username,password", [
    ("ravi@polypack.example", "wrong-password-123"),
    ("nobody@polypack.example", "whatever-password"),
    ("RAVI@polypack.example ", "wrong-password-123"),
])
def test_bad_credentials_rejected_generically(client: TestClient, username, password) -> None:
    r = login(client, username, password)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert r.json()["error"]["message"] == "Invalid username or password"
    assert SETTINGS.session_cookie_name not in client.cookies


def test_username_is_case_insensitive(client: TestClient) -> None:
    assert login(client, "  Ravi@PolyPack.example ").status_code == 200


def test_protected_endpoint_requires_authentication(client: TestClient) -> None:
    r = client.get("/api/auth/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "NOT_AUTHENTICATED"
    client.cookies.set(SETTINGS.session_cookie_name, "forged-token-value")
    assert client.get("/api/auth/me").status_code == 401


def test_passwords_are_argon2_hashes_not_plaintext(seeded, owner_engine) -> None:
    rows = q(owner_engine, "SELECT username, password_hash FROM user_accounts")
    assert len(rows) >= 6
    hashes = [h for _, h in rows]
    assert all(h.startswith("$argon2id$") for h in hashes)
    assert all(DEMO_PASSWORD not in h for h in hashes)
    assert len(set(hashes)) == len(hashes)  # unique salt per account
    with pytest.raises(Exception, match="password_hash_argon2"):
        q(owner_engine, "UPDATE user_accounts SET password_hash='plaintext' WHERE username="
          "'ravi@polypack.example'")


def test_session_tokens_stored_only_as_digests(client: TestClient, owner_engine) -> None:
    login(client, "ravi@polypack.example")
    token = client.cookies.get(SETTINGS.session_cookie_name)
    rows = q(owner_engine, "SELECT token_hash, csrf_token_hash FROM user_sessions")
    assert token and all(token not in (a, b) for a, b in rows)


def test_logout_requires_csrf_and_revokes_session(client: TestClient) -> None:
    login(client, "karan@polypack.example")
    r = client.post("/api/auth/logout", headers={"Origin": SETTINGS.allowed_origin_list[0]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_FAILED"
    r = client.post("/api/auth/logout", headers={**csrf_headers(client), "X-CSRF-Token": "wrong"})
    assert r.status_code == 403
    stolen = client.cookies.get(SETTINGS.session_cookie_name)
    assert client.post("/api/auth/logout", headers=csrf_headers(client)).status_code == 204
    client.cookies.set(SETTINGS.session_cookie_name, stolen)  # replaying the old cookie fails
    assert client.get("/api/auth/me").status_code == 401


def test_cross_origin_state_change_rejected(client: TestClient) -> None:
    r = login(client, "ravi@polypack.example", origin="https://attacker.example")
    assert r.status_code == 403 and r.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"
    r = client.post("/api/auth/login", json={"username": "ravi@polypack.example",
                                             "password": DEMO_PASSWORD},
                    headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


def test_inactive_account_rejected(client: TestClient, fixture_user, owner_engine) -> None:
    q(owner_engine, "UPDATE user_accounts SET is_active=false WHERE employee_id=:e", e=fixture_user)
    assert login(client, TEST_USER, TEST_PW).status_code == 401
    audit = q(owner_engine, "SELECT outcome, details->>'reason' FROM audit_events WHERE "
              "actor_employee_id=:e AND action='auth.login'", e=fixture_user)
    assert ("denied", "account_inactive") in audit


def test_inactive_employee_rejected(client: TestClient, fixture_user, owner_engine) -> None:
    q(owner_engine, "UPDATE employees SET status='Inactive' WHERE employee_id=:e", e=fixture_user)
    assert login(client, TEST_USER, TEST_PW).status_code == 401


def test_deactivation_takes_effect_on_existing_session(client: TestClient, fixture_user,
                                                       owner_engine) -> None:
    assert login(client, TEST_USER, TEST_PW).status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    q(owner_engine, "UPDATE user_accounts SET is_active=false WHERE employee_id=:e", e=fixture_user)
    assert client.get("/api/auth/me").status_code == 401
    assert q(owner_engine, "SELECT revoked_reason FROM user_sessions s JOIN user_accounts u USING "
             "(user_id) WHERE u.employee_id=:e", e=fixture_user) == [("account_inactive",)]


def test_role_change_is_not_stale(client: TestClient, fixture_user, owner_engine) -> None:
    login(client, TEST_USER, TEST_PW)
    assert "approval:decide" not in client.get("/api/auth/me").json()["user"]["permissions"]
    q(owner_engine, "UPDATE employees SET app_role='MANAGER' WHERE employee_id=:e", e=fixture_user)
    me = client.get("/api/auth/me").json()["user"]
    assert me["role"] == "MANAGER" and "approval:decide" in me["permissions"]


def test_senior_approver_representable_in_isolated_fixture(client: TestClient, fixture_user,
                                                           owner_engine) -> None:
    q(owner_engine, "UPDATE employees SET app_role='SENIOR_APPROVER' WHERE employee_id=:e", e=fixture_user)
    r = login(client, TEST_USER, TEST_PW)
    assert r.json()["user"]["role"] == "SENIOR_APPROVER"
    assert "approval:decide" in r.json()["user"]["permissions"]


def test_lockout_after_repeated_failures(client: TestClient, fixture_user, owner_engine) -> None:
    for _ in range(SETTINGS.login_max_failed_attempts):
        assert login(client, TEST_USER, "not-the-password").status_code == 401
    # Correct password is refused while locked.
    assert login(client, TEST_USER, TEST_PW).status_code == 401
    locked = q(owner_engine, "SELECT locked_until FROM user_accounts WHERE employee_id=:e", e=fixture_user)
    assert locked[0][0] is not None


def test_idle_timeout_and_absolute_expiry(client: TestClient, fixture_user) -> None:
    clock = FixedClock(datetime(2026, 12, 5, 8, 0, tzinfo=UTC))
    client.app.dependency_overrides[get_clock] = lambda: clock
    assert login(client, TEST_USER, TEST_PW).status_code == 200
    clock.advance(minutes=SETTINGS.session_idle_timeout_minutes - 1)
    assert client.get("/api/auth/me").status_code == 200  # activity refreshes last_seen
    clock.advance(minutes=SETTINGS.session_idle_timeout_minutes)
    assert client.get("/api/auth/me").status_code == 401  # idle timeout

    assert login(client, TEST_USER, TEST_PW).status_code == 200
    for _ in range(SETTINGS.session_absolute_ttl_minutes // 60 + 1):
        clock.advance(minutes=60)  # stays active, but the absolute lifetime still ends
        r = client.get("/api/auth/me")
    assert r.status_code == 401


def test_login_events_are_audited(client: TestClient, owner_engine) -> None:
    login(client, "laila@polypack.example")
    login(client, "laila@polypack.example", "bad-password-xyz")
    rows = q(owner_engine, "SELECT outcome, actor_type, correlation_id IS NOT NULL FROM audit_events "
             "WHERE action='auth.login' AND actor_employee_id='EMP004'")
    assert ("success", "human", True) in rows and ("denied", "human", True) in rows
    assert not q(owner_engine, "SELECT 1 FROM audit_events WHERE details::text ILIKE :p",
                 p=f"%{DEMO_PASSWORD}%")


# ---- Permission foundations ----

def test_admin_separation_of_duties() -> None:
    admin = ROLE_PERMISSIONS["ADMIN"]
    for forbidden in (Permission.APPROVAL_DECIDE, Permission.PR_CREATE, Permission.FINANCE_READ,
                      Permission.SO_HOLD_REVIEW):
        assert forbidden not in admin
    assert Permission.FINANCE_READ not in ROLE_PERMISSIONS["EMPLOYEE"]  # TS06 foundation
    assert Permission.APPROVAL_DECIDE not in ROLE_PERMISSIONS["EMPLOYEE"]  # TS07 foundation
    assert permissions_for("UNKNOWN_ROLE") == frozenset()


def test_require_permission_denies_and_audits(client: TestClient, owner_engine) -> None:
    router = APIRouter()

    @router.get("/api/test-finance")
    def finance_only(user=Depends(require_permission(Permission.FINANCE_READ))):  # noqa: B008
        return {"ok": user.employee_id}

    client.app.include_router(router)
    login(client, "ravi@polypack.example")
    r = client.get("/api/test-finance")
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
    assert q(owner_engine, "SELECT count(*) FROM audit_events WHERE action='authz.permission_denied' "
             "AND actor_employee_id='EMP001'")[0][0] >= 1
    client.cookies.clear()
    login(client, "laila@polypack.example")
    assert client.get("/api/test-finance").json() == {"ok": "EMP004"}
    client.cookies.clear()
    login(client, "imran@polypack.example")  # administrator: no finance data
    assert client.get("/api/test-finance").status_code == 403


def test_client_supplied_role_is_ignored(client: TestClient) -> None:
    r = client.post("/api/auth/login", json={"username": "ravi@polypack.example",
                                             "password": DEMO_PASSWORD, "role": "ADMIN"},
                    headers={"Origin": SETTINGS.allowed_origin_list[0]})
    assert r.json()["user"]["role"] == "EMPLOYEE"
    assert client.get("/api/auth/me", headers={"X-Role": "ADMIN"}).json()["user"]["role"] == "EMPLOYEE"


def test_lockout_window_expires(client: TestClient, fixture_user, owner_engine) -> None:
    q(owner_engine, "UPDATE user_accounts SET locked_until = now() - interval '1 minute' "
      "WHERE employee_id=:e", e=fixture_user)
    assert login(client, TEST_USER, TEST_PW).status_code == 200

