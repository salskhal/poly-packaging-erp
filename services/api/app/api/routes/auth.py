from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.api.deps import AppClock, AppSettings, CurrentUser, DbSession
from app.core.config import Settings
from app.schemas.auth import CurrentUserOut, LoginRequest, SessionOut
from app.services import auth as auth_service
from app.services.auth import AuthContext

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_out(ctx: AuthContext) -> CurrentUserOut:
    return CurrentUserOut(employee_id=ctx.employee_id, full_name=ctx.full_name, email=ctx.email,
                          department_code=ctx.department_code, role=ctx.role,
                          source_role=ctx.source_role,
                          permissions=sorted(p.value for p in ctx.permissions),
                          session_expires_at=ctx.session_expires_at)


def _set_cookies(response: Response, settings: Settings, session_token: str, csrf: str) -> None:
    max_age = settings.session_absolute_ttl_minutes * 60
    common = {"max_age": max_age, "path": "/", "secure": settings.session_cookie_secure,
              "samesite": "lax"}
    response.set_cookie(settings.session_cookie_name, session_token, httponly=True, **common)
    # Readable by the frontend so it can echo it in X-CSRF-Token.
    response.set_cookie(settings.csrf_cookie_name, csrf, httponly=False, **common)


@router.post("/login", response_model=SessionOut)
def login(body: LoginRequest, request: Request, response: Response, db: DbSession,
          clock: AppClock, settings: AppSettings) -> SessionOut:
    result = auth_service.login(db, username=body.username, password=body.password, clock=clock,
                                settings=settings, user_agent=request.headers.get("User-Agent"),
                                presented_token=request.cookies.get(settings.session_cookie_name))
    _set_cookies(response, settings, result.session_token, result.csrf_token)
    response.headers["Cache-Control"] = "no-store"
    return SessionOut(user=_user_out(result.context))


@router.post("/logout", status_code=204)
def logout(user: CurrentUser, db: DbSession, clock: AppClock, settings: AppSettings) -> Response:
    auth_service.logout(db, ctx=user, clock=clock)
    response = Response(status_code=204)
    for name in (settings.session_cookie_name, settings.csrf_cookie_name):
        response.delete_cookie(name, path="/", secure=settings.session_cookie_secure,
                               samesite="lax")
    return response


@router.get("/me", response_model=SessionOut)
def me(user: CurrentUser, response: Response) -> SessionOut:
    response.headers["Cache-Control"] = "no-store"
    return SessionOut(user=_user_out(user))
