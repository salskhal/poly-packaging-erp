from __future__ import annotations

from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker


def test_runtime_role_can_connect(app_engine) -> None:
    with app_engine.connect() as c:
        assert c.execute(text("SELECT current_user")).scalar() == "pp_app"
        assert c.execute(text("SHOW TimeZone")).scalar() == "UTC"


def test_liveness(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert len(r.headers["X-Request-ID"]) >= 8


def test_readiness_reports_schema_revision(client: TestClient) -> None:
    r = client.get("/api/health/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ready" and body["database"]["schema_revision"] == "0002"
    assert set(body["ollama"]) == {"reachable", "model", "model_installed"}


def test_readiness_503_when_database_unavailable(client: TestClient) -> None:
    from app.core.db import get_db

    bad = sessionmaker(bind=create_engine(
        "postgresql+psycopg://nobody:wrong@127.0.0.1:1/none", connect_args={"connect_timeout": 1}))

    def _bad_db():  # type: ignore[no-untyped-def]
        s = bad()
        try:
            yield s
        finally:
            s.close()

    client.app.dependency_overrides[get_db] = _bad_db
    r = client.get("/api/health/ready")
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "NOT_READY"
    assert "password" not in r.text.lower()


def test_correlation_id_is_echoed_and_in_errors(client: TestClient) -> None:
    r = client.get("/api/does-not-exist", headers={"X-Request-ID": "test-correlation-123"})
    assert r.status_code == 404
    assert r.headers["X-Request-ID"] == "test-correlation-123"
    assert r.json()["error"] == {"code": "NOT_FOUND", "message": "Not Found",
                                 "correlation_id": "test-correlation-123"}


def test_invalid_correlation_id_is_replaced(client: TestClient) -> None:
    r = client.get("/api/health", headers={"X-Request-ID": "bad id with spaces <script>"})
    assert r.headers["X-Request-ID"] != "bad id with spaces <script>"


def test_unhandled_errors_do_not_leak_internals(client: TestClient) -> None:
    router = APIRouter()

    @router.get("/api/test-boom")
    def boom() -> None:
        raise RuntimeError("secret connection string postgresql://u:p@h/db")

    client.app.include_router(router)
    r = client.get("/api/test-boom")
    assert r.status_code == 500
    body = r.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert "secret" not in r.text and "Traceback" not in r.text
    assert body["error"]["correlation_id"] == r.headers["X-Request-ID"]


def test_validation_error_envelope(client: TestClient) -> None:
    r = client.post("/api/auth/login", json={"username": "x"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
