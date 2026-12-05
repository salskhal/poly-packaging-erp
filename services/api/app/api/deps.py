"""Request dependencies: authentication, CSRF and permission enforcement.

All authorisation is enforced here and in services. Frontend role awareness
is cosmetic only.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.clock import Clock, business_today, get_clock
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.errors import PermissionDenied
from app.core.permissions import Permission
from app.services import audit
from app.services.auth import AuthContext, authenticate_session, check_csrf

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CSRF_HEADER = "X-CSRF-Token"

DbSession = Annotated[Session, Depends(get_db)]
AppClock = Annotated[Clock, Depends(get_clock)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def get_current_user(request: Request, db: DbSession, clock: AppClock,
                     settings: AppSettings) -> AuthContext:
    ctx = authenticate_session(db, token=request.cookies.get(settings.session_cookie_name),
                               clock=clock, settings=settings)
    # Cookie-authenticated state-changing requests must echo the per-session
    # CSRF token (synchronizer token, compared against the stored digest).
    if request.method not in SAFE_METHODS and not check_csrf(ctx, request.headers.get(CSRF_HEADER)):
        audit.record(db, action="security.csrf_rejected", outcome="denied",
                     actor_employee_id=ctx.employee_id,
                     details={"method": request.method, "path": request.url.path})
        db.commit()
        raise PermissionDenied("Missing or invalid CSRF token", code="CSRF_FAILED")
    return ctx


CurrentUser = Annotated[AuthContext, Depends(get_current_user)]


def require_permission(permission: Permission) -> Callable[..., AuthContext]:
    def dependency(request: Request, user: CurrentUser, db: DbSession) -> AuthContext:
        if not user.has(permission):
            audit.record(db, action="authz.permission_denied", outcome="denied",
                         actor_employee_id=user.employee_id,
                         details={"permission": permission.value, "path": request.url.path})
            db.commit()
            raise PermissionDenied("You do not have permission to perform this action")
        return user

    return dependency


def get_business_date(clock: AppClock, settings: AppSettings) -> date:
    """Today's date in the business time zone (Asia/Dubai), from the injectable clock."""
    return business_today(clock, settings.tz)


BusinessDate = Annotated[date, Depends(get_business_date)]
