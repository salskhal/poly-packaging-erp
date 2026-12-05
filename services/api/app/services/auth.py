"""Authentication service: login, session validation, logout.

Sessions are opaque random tokens; only their SHA-256 digests are stored.
Every request re-reads the account, employee and role from the database, so
deactivation or a role change takes effect on the next request.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import NotAuthenticated
from app.core.permissions import Permission, permissions_for
from app.core.security import (
    digests_match,
    new_token,
    token_digest,
    verify_dummy_password,
    verify_password,
)
from app.models import Employee, UserAccount, UserSession
from app.services import audit

INVALID_CREDENTIALS = "Invalid username or password"
LAST_SEEN_WRITE_INTERVAL = timedelta(seconds=60)


@dataclass(frozen=True)
class AuthContext:
    user_id: uuid.UUID
    session_id: uuid.UUID
    employee_id: str
    full_name: str
    email: str
    department_code: str
    role: str
    source_role: str | None
    permissions: frozenset[Permission]
    session_expires_at: datetime
    csrf_token_hash: str
    # Set by the server, never from a request. Sessions are always "human"; the M4
    # assistant must derive its context with ``access.agent_context``.
    actor_type: str = "human"

    def has(self, permission: Permission) -> bool:
        return permission in self.permissions


@dataclass(frozen=True)
class LoginResult:
    session_token: str
    csrf_token: str
    context: AuthContext


def _context(sess: UserSession, user: UserAccount, emp: Employee) -> AuthContext:
    return AuthContext(
        user_id=user.user_id, session_id=sess.session_id, employee_id=emp.employee_id,
        full_name=emp.full_name, email=emp.email, department_code=emp.department_code,
        role=emp.app_role, source_role=emp.source_role, permissions=permissions_for(emp.app_role),
        session_expires_at=sess.expires_at, csrf_token_hash=sess.csrf_token_hash)


def login(db: Session, *, username: str, password: str, clock: Clock, settings: Settings,
          user_agent: str | None, presented_token: str | None = None) -> LoginResult:
    now = clock.now()
    uname = username.strip().lower()
    row = db.execute(
        select(UserAccount, Employee).join(Employee, Employee.employee_id == UserAccount.employee_id)
        .where(UserAccount.username == uname).with_for_update(of=UserAccount)
    ).first()

    def fail(reason: str, employee_id: str | None = None) -> NotAuthenticated:
        audit.record(db, action="auth.login", outcome="denied" if employee_id else "failed",
                     actor_employee_id=employee_id, entity_type="user_account",
                     details={"reason": reason})
        db.commit()
        return NotAuthenticated(INVALID_CREDENTIALS, code="INVALID_CREDENTIALS")

    if row is None:
        verify_dummy_password(password)
        raise fail("unknown_username")
    user, emp = row
    # Always spend one Argon2 verification so every failure path takes similar time.
    password_ok = verify_password(password, user.password_hash)
    if user.locked_until is not None and user.locked_until > now:
        raise fail("account_locked", emp.employee_id)
    window = timedelta(minutes=settings.login_lockout_minutes)
    if user.last_failed_login_at is not None and now - user.last_failed_login_at > window:
        user.failed_login_count = 0  # old failures expire after the lockout window
    if not password_ok:
        user.failed_login_count += 1
        user.last_failed_login_at = now
        reason = "bad_password"
        if user.failed_login_count >= settings.login_max_failed_attempts:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_login_count = 0
            reason = "bad_password_locked"
        raise fail(reason, emp.employee_id)
    if not user.is_active:
        raise fail("account_inactive", emp.employee_id)
    if emp.status != "Active":
        raise fail("employee_inactive", emp.employee_id)

    user.failed_login_count = 0
    user.locked_until = None
    user.last_failed_login_at = None
    user.last_login_at = now
    if presented_token:  # a new login replaces whatever session the browser presented
        old = db.scalar(select(UserSession).where(
            UserSession.token_hash == token_digest(presented_token),
            UserSession.revoked_at.is_(None)))
        if old is not None:
            old.revoked_at, old.revoked_reason = now, "superseded_by_login"
    token, csrf = new_token(), new_token()
    sess = UserSession(
        user_id=user.user_id, token_hash=token_digest(token), csrf_token_hash=token_digest(csrf),
        created_at=now, last_seen_at=now,
        expires_at=now + timedelta(minutes=settings.session_absolute_ttl_minutes),
        user_agent=(user_agent or "")[:300] or None)
    db.add(sess)
    db.flush()
    audit.record(db, action="auth.login", outcome="success", actor_employee_id=emp.employee_id,
                 entity_type="user_session", entity_id=str(sess.session_id))
    db.commit()
    return LoginResult(session_token=token, csrf_token=csrf, context=_context(sess, user, emp))


def authenticate_session(db: Session, *, token: str | None, clock: Clock,
                         settings: Settings) -> AuthContext:
    if not token:
        raise NotAuthenticated("Authentication required")
    row = db.execute(
        select(UserSession, UserAccount, Employee)
        .join(UserAccount, UserAccount.user_id == UserSession.user_id)
        .join(Employee, Employee.employee_id == UserAccount.employee_id)
        .where(UserSession.token_hash == token_digest(token))
    ).first()
    if row is None:
        raise NotAuthenticated("Session is invalid or has expired")
    sess, user, emp = row
    now = clock.now()
    reason = None
    if sess.revoked_at is not None:
        reason = "revoked"
    elif now >= sess.expires_at:
        reason = "expired"
    elif now - sess.last_seen_at >= timedelta(minutes=settings.session_idle_timeout_minutes):
        reason = "idle_timeout"
    elif not user.is_active:
        reason = "account_inactive"
    elif emp.status != "Active":
        reason = "employee_inactive"
    if reason is not None:
        if sess.revoked_at is None:
            sess.revoked_at, sess.revoked_reason = now, reason
            db.commit()
        if reason in ("account_inactive", "employee_inactive"):
            from app.agents.drafts import get_assistant_store

            get_assistant_store().purge_user(user.user_id)
        raise NotAuthenticated("Session is invalid or has expired")
    if now - sess.last_seen_at >= LAST_SEEN_WRITE_INTERVAL:
        sess.last_seen_at = now
        db.commit()
    return _context(sess, user, emp)


def check_csrf(ctx: AuthContext, header_token: str | None) -> bool:
    return bool(header_token) and digests_match(token_digest(header_token or ""),
                                                ctx.csrf_token_hash)


def logout(db: Session, *, ctx: AuthContext, clock: Clock) -> None:
    from app.agents.drafts import get_assistant_store

    sess = db.get(UserSession, ctx.session_id)
    if sess is not None and sess.revoked_at is None:
        sess.revoked_at, sess.revoked_reason = clock.now(), "logout"
    get_assistant_store().purge_user(ctx.user_id)
    audit.record(db, action="auth.logout", outcome="success", actor_employee_id=ctx.employee_id,
                 entity_type="user_session", entity_id=str(ctx.session_id))
    db.commit()
