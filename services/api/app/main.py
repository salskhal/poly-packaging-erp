"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.exc import OperationalError

from app.api.routes import assistant, auth, business, health, workflow
from app.core.config import get_settings
from app.core.db import get_engine
from app.core.db_guard import privilege_violations
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import OriginGuardMiddleware, RequestContextMiddleware

log = logging.getLogger("app.startup")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        problems = privilege_violations(get_engine())
    except OperationalError:
        log.warning("database unreachable at startup; readiness will report it")
        problems = []
    if problems:
        raise RuntimeError("Refusing to start: DATABASE_URL must use the least-privilege runtime "
                           "role. " + "; ".join(problems))
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    production = settings.app_env == "production"
    app = FastAPI(title="Poly Packaging ERP API", version="0.1.0", lifespan=lifespan,
                  docs_url=None if production else "/api/docs",
                  openapi_url=None if production else "/api/openapi.json", redoc_url=None)
    install_error_handlers(app)
    # Added last = outermost: RequestContext wraps OriginGuard wraps the routes.
    app.add_middleware(OriginGuardMiddleware, allowed_origins=settings.allowed_origin_list)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(business.router)
    app.include_router(workflow.router)
    app.include_router(assistant.router)
    return app


app = create_app()
