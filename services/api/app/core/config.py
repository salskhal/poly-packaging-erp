"""Typed application configuration (environment variables / .env)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

API_DIR = Path(__file__).resolve().parents[2]  # services/api (or /app in the container)
# Repository root when running from a checkout; inside the container there is no
# repository, so fall back to the API directory (paths there are absolute anyway).
REPO_ROOT = API_DIR.parents[1] if (API_DIR.parent.name == "services") else API_DIR


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", API_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    database_url: SecretStr = Field(..., description="Runtime (least-privilege) DB URL")
    migration_database_url: SecretStr | None = Field(
        None, description="Owner/migration DB URL (Alembic, importer, seed)"
    )
    test_database_url: SecretStr | None = None
    test_migration_database_url: SecretStr | None = None
    pp_app_user: str = "pp_app"

    business_timezone: str = "Asia/Dubai"
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    session_cookie_name: str = "pp_session"
    csrf_cookie_name: str = "pp_csrf"
    session_cookie_secure: bool = True
    session_absolute_ttl_minutes: int = Field(480, ge=5, le=24 * 60)
    session_idle_timeout_minutes: int = Field(120, ge=5, le=24 * 60)
    login_max_failed_attempts: int = Field(5, ge=1)
    login_lockout_minutes: int = Field(15, ge=1)

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:8b"
    ollama_timeout_seconds: float = Field(120.0, ge=1.0, le=600.0)
    ollama_keep_alive: str = "30m"
    ollama_num_ctx: int = Field(4096, ge=2048, le=32768)
    ollama_num_predict: int = Field(384, ge=64, le=2048)

    assistant_max_graph_steps: int = Field(12, ge=2, le=30)
    assistant_max_tool_calls: int = Field(6, ge=1, le=20)
    assistant_draft_ttl_minutes: int = Field(15, ge=1, le=240)
    assistant_max_history_messages: int = Field(16, ge=4, le=60)

    # Departments whose staff may post goods receipts (decision L6).
    receiving_departments: str = "PROCUREMENT"
    idempotency_ttl_hours: int = Field(168, ge=1, le=24 * 30)

    workbook_path: str = "requirements/Poly_Packaging_Sample_Dataset.xlsx"
    demo_user_password: SecretStr | None = None

    @field_validator("business_timezone")
    @classmethod
    def _valid_tz(cls, v: str) -> str:
        ZoneInfo(v)
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.business_timezone)

    @property
    def allowed_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def receiving_department_set(self) -> frozenset[str]:
        return frozenset(d.strip() for d in self.receiving_departments.split(",") if d.strip())

    def resolved_workbook_path(self) -> Path:
        p = Path(self.workbook_path)
        return p if p.is_absolute() else REPO_ROOT / p


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
