from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.deps import AppSettings, DbSession
from app.core.errors import error_body
from app.integrations import ollama

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("")
def liveness() -> dict[str, str]:
    """Process is up (no dependencies checked)."""
    return {"status": "ok"}


@router.get("/ready")
def readiness(db: DbSession, settings: AppSettings) -> JSONResponse:
    """Ready when PostgreSQL answers and the schema is migrated. Ollama status is
    informational: the ERP keeps working without the assistant."""
    try:
        version = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:  # noqa: BLE001
        return JSONResponse(error_body("NOT_READY", "Database is unavailable or not migrated"),
                            status_code=503)
    if not version:
        return JSONResponse(error_body("NOT_READY", "Database schema is not migrated"), 503)
    if settings.app_env == "production":  # no internal details to anonymous callers
        return JSONResponse({"status": "ready"})
    return JSONResponse({"status": "ready", "database": {"reachable": True,
                                                         "schema_revision": version},
                         "ollama": ollama.probe(settings.ollama_base_url, settings.ollama_model)})
