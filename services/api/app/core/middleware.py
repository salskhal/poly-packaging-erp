"""Correlation-id / access-log middleware and the browser-origin guard."""

from __future__ import annotations

import logging
import re
import time
import uuid

from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.errors import error_body
from app.core.logging import correlation_id_var

log = logging.getLogger("app.request")
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _has_nul(request: Request) -> bool:
    scope = request.scope
    raw = scope.get("raw_path") or b""
    query = scope.get("query_string", b"")
    return ("\x00" in scope.get("path", "") or b"\x00" in raw + query
            or b"%00" in raw.lower() + b"\n" + query.lower())


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("X-Request-ID", "")
        cid = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        token = correlation_id_var.set(cid)
        start = time.perf_counter()
        try:
            try:
                if _has_nul(request):  # PostgreSQL text cannot hold NUL: reject before any query
                    response = JSONResponse(error_body("VALIDATION_ERROR",
                                                       "Request contains a NUL character"), 422)
                else:
                    response = await call_next(request)
            except Exception:  # never leak internals; keep the correlation id
                log.exception("unhandled_error")
                response = JSONResponse(error_body("INTERNAL_ERROR",
                                                   "An unexpected error occurred"), 500)
            response.headers["X-Request-ID"] = cid
            # API responses are user-specific: never store them in shared or browser caches.
            if request.url.path.startswith("/api/") and "Cache-Control" not in response.headers:
                response.headers["Cache-Control"] = "no-store"
                response.headers["Vary"] = "Cookie"
            log.info("request", extra={"method": request.method, "path": request.url.path,
                                       "status": response.status_code,
                                       "duration_ms": round((time.perf_counter() - start) * 1000, 1)})
            return response
        finally:
            correlation_id_var.reset(token)


class OriginGuardMiddleware(BaseHTTPMiddleware):
    """Rejects state-changing browser requests from origins that are not allowed
    (defence in depth next to SameSite=Lax cookies and the CSRF token; also
    protects the unauthenticated login endpoint against login CSRF)."""

    def __init__(self, app, allowed_origins: list[str]) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self.allowed = set(allowed_origins)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method in UNSAFE_METHODS:
            origin = request.headers.get("Origin")
            site = request.headers.get("Sec-Fetch-Site")
            if (origin is not None and origin.rstrip("/") not in self.allowed) or site == "cross-site":
                return JSONResponse(error_body("ORIGIN_NOT_ALLOWED",
                                               "Request origin is not allowed"), 403)
        return await call_next(request)
