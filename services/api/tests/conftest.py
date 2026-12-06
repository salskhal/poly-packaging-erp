"""Test fixtures. Tests ONLY ever touch the isolated test database
(TEST_DATABASE_URL / TEST_MIGRATION_DATABASE_URL, name must end in "_test").
The schema there is dropped and re-created at the start of the session."""

from __future__ import annotations

import argparse
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

API_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = API_DIR.parents[1]

# --- Redirect ALL application database access to the test database BEFORE the
# application settings are first read (env vars take precedence over .env). ---
_file_env = dotenv_values(REPO_ROOT / ".env") if (REPO_ROOT / ".env").exists() else {}


def _env(name: str) -> str | None:
    return os.environ.get(name) or _file_env.get(name)


TEST_APP_URL = _env("TEST_DATABASE_URL")
TEST_OWNER_URL = _env("TEST_MIGRATION_DATABASE_URL")
if not TEST_APP_URL or not TEST_OWNER_URL:
    pytest.exit("TEST_DATABASE_URL and TEST_MIGRATION_DATABASE_URL must be set (see .env.example)",
                returncode=2)
for _u in (TEST_APP_URL, TEST_OWNER_URL):
    _db = make_url(_u).database or ""
    if not _db.endswith("_test"):
        pytest.exit(f"refusing to run tests against non-test database {_db!r}", returncode=2)
    if _db == make_url(_env("DATABASE_URL") or "postgresql://x/none").database:
        pytest.exit("test database must differ from the primary database", returncode=2)

os.environ["DATABASE_URL"] = TEST_APP_URL
os.environ["MIGRATION_DATABASE_URL"] = TEST_OWNER_URL
os.environ["APP_ENV"] = "test"
os.environ["SESSION_COOKIE_SECURE"] = "false"
os.environ.setdefault("DEMO_USER_PASSWORD", _env("DEMO_USER_PASSWORD") or "Test-Only-Passw0rd!")

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402

get_settings.cache_clear()
SETTINGS = get_settings()
DEMO_PASSWORD = SETTINGS.demo_user_password.get_secret_value()  # type: ignore[union-attr]
WORKBOOK = SETTINGS.resolved_workbook_path()
ORIGIN = SETTINGS.allowed_origin_list[0]


def alembic_cfg():  # type: ignore[no-untyped-def]
    from alembic.config import Config

    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "migrations"))
    cfg.cmd_opts = argparse.Namespace(x=[f"db_url={TEST_OWNER_URL}"])
    return cfg


def migrate(to: str) -> None:
    from alembic import command

    if to == "base":
        command.downgrade(alembic_cfg(), "base")
    else:
        command.upgrade(alembic_cfg(), to)


def drop_everything(engine: Engine) -> None:
    """Return the test database to an empty schema (also clears a broken state)."""
    with engine.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS alembic_version"))
        tables = c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")
                           ).scalars().all()
        for t in tables:
            c.execute(text(f'DROP TABLE IF EXISTS "{t}" CASCADE'))
        for s in c.execute(text("SELECT sequencename FROM pg_sequences WHERE schemaname='public'")
                           ).scalars().all():
            c.execute(text(f'DROP SEQUENCE IF EXISTS "{s}" CASCADE'))


def truncate_all(engine: Engine) -> None:
    with engine.begin() as c:
        tables = c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' "
                                "AND tablename <> 'alembic_version'")).scalars().all()
        c.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) +
                       " RESTART IDENTITY CASCADE"))
        for s in ("purchase_request_number_seq", "purchase_order_number_seq"):
            c.execute(text(f"ALTER SEQUENCE {s} RESTART WITH 1"))


def seed_all(engine: Engine):  # type: ignore[no-untyped-def]
    from seed.importer import import_workbook
    from seed.synthetic import seed_synthetic
    from seed.workbook import read_workbook

    with Session(engine) as s, s.begin():
        rep = import_workbook(s, read_workbook(WORKBOOK))
        syn = seed_synthetic(s, demo_password=DEMO_PASSWORD, app_env="test")
    return rep, syn


requires_workbook = pytest.mark.skipif(
    not WORKBOOK.is_file(), reason=f"original workbook not present at {WORKBOOK}")


@pytest.fixture(scope="session")
def owner_engine() -> Iterator[Engine]:
    eng = create_engine(TEST_OWNER_URL)
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def app_engine() -> Iterator[Engine]:
    eng = create_engine(TEST_APP_URL, connect_args={"options": "-c timezone=UTC"})
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def migrated(owner_engine: Engine) -> None:
    drop_everything(owner_engine)
    migrate("head")


@pytest.fixture(scope="session")
def seeded(migrated: None, owner_engine: Engine):  # type: ignore[no-untyped-def]
    if not WORKBOOK.is_file():
        pytest.skip(f"original workbook not present at {WORKBOOK}")
    truncate_all(owner_engine)
    return seed_all(owner_engine)


@pytest.fixture
def owner_conn(migrated: None, owner_engine: Engine):  # type: ignore[no-untyped-def]
    """Owner connection inside a transaction that is always rolled back."""
    with owner_engine.connect() as conn:
        tx = conn.begin()
        try:
            yield conn
        finally:
            tx.rollback()


@pytest.fixture
def client(seeded, app_engine: Engine):  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    from app.core.db import get_db
    from app.main import create_app

    factory = sessionmaker(bind=app_engine, autoflush=False, expire_on_commit=False)

    def _db():  # type: ignore[no-untyped-def]
        s = factory()
        try:
            yield s
        finally:
            if s.in_transaction():
                s.rollback()
            s.close()

    app = create_app()
    app.dependency_overrides[get_db] = _db
    with TestClient(app, base_url="http://testserver") as c:
        yield c


def login(client, username: str, password: str = "", origin: str | None = ORIGIN):  # type: ignore[no-untyped-def]
    headers = {"Origin": origin} if origin else {}
    return client.post("/api/auth/login", json={"username": username,
                                                "password": password or DEMO_PASSWORD},
                       headers=headers)


def csrf_headers(client) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return {"X-CSRF-Token": client.cookies.get(SETTINGS.csrf_cookie_name) or "",
            "Origin": ORIGIN}


# ---- isolated test-only account (never part of the demo dataset) ----

TEST_USER = "fixture.user@test.example"
TEST_PW = "Fixture-Only-Passw0rd!"


def q(engine, sql: str, **p):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        res = c.execute(text(sql), p)
        return res.all() if res.returns_rows else []


@pytest.fixture
def fixture_user(seeded, owner_engine) -> Iterator[str]:
    """Isolated test-only employee + account (never part of the demo dataset)."""
    q(owner_engine, """
        INSERT INTO employees (employee_id, full_name, department_code, app_role, email, status, record_source)
        VALUES ('TST-001', 'Fixture User', 'PRODUCTION', 'EMPLOYEE', :e, 'Active', 'application')""",
      e=TEST_USER)
    q(owner_engine, "INSERT INTO user_accounts (employee_id, username, password_hash, record_source) "
      "VALUES ('TST-001', :u, :h, 'application')", u=TEST_USER, h=hash_password(TEST_PW))
    yield "TST-001"
    q(owner_engine, "DELETE FROM user_sessions WHERE user_id IN (SELECT user_id FROM user_accounts "
      "WHERE employee_id='TST-001')")
    q(owner_engine, "DELETE FROM audit_events WHERE actor_employee_id='TST-001'")
    q(owner_engine, "DELETE FROM user_accounts WHERE employee_id='TST-001'")
    q(owner_engine, "DELETE FROM employees WHERE employee_id='TST-001'")


# ---- M2 helpers ----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def clean_seed(seeded, owner_engine):  # type: ignore[no-untyped-def]
    """Re-import the pristine dataset once per M2 module (independent of test order)."""
    truncate_all(owner_engine)
    return seed_all(owner_engine)


@pytest.fixture
def owner_session(clean_seed, owner_engine) -> Iterator[Session]:  # type: ignore[no-untyped-def]
    """ORM session on the test DB inside a transaction that is always rolled back:
    lets a test change business records and re-run a service without side effects."""
    with owner_engine.connect() as conn:
        tx = conn.begin()
        s = Session(bind=conn, join_transaction_mode="create_savepoint")
        try:
            yield s
        finally:
            s.close()
            tx.rollback()


def make_ctx(employee_id: str, role: str, department: str = "PROCUREMENT"):  # type: ignore[no-untyped-def]
    """Authenticated context for calling services directly (as the M4 tools will)."""
    import uuid
    from datetime import UTC, datetime

    from app.core.permissions import permissions_for
    from app.services.auth import AuthContext

    return AuthContext(user_id=uuid.uuid4(), session_id=uuid.uuid4(), employee_id=employee_id,
                       full_name=employee_id, email=f"{employee_id}@test.example",
                       department_code=department, role=role, source_role=None,
                       permissions=permissions_for(role), session_expires_at=datetime.now(UTC),
                       csrf_token_hash="")


@pytest.fixture
def pin_clock(client):  # type: ignore[no-untyped-def]
    """pin_clock("2026-12-04T09:00:00+04:00") fixes the API's business clock."""
    from datetime import datetime

    from app.core.clock import FixedClock, get_clock

    def _pin(iso: str) -> None:
        clock = FixedClock(datetime.fromisoformat(iso))
        client.app.dependency_overrides[get_clock] = lambda: clock

    yield _pin
    client.app.dependency_overrides.pop(get_clock, None)


# ---- M3 ------------------------------------------------------------------------------------

@pytest.fixture
def world(client, owner_engine, app_engine):  # type: ignore[no-untyped-def]
    """Fresh dataset + pinned clock for a test that commits business transactions."""
    from tests.m3 import World, reset

    reset(owner_engine)
    yield World(client, owner_engine, app_engine)
    client.app.dependency_overrides.clear()


@pytest.fixture(scope="module", autouse=True)
def _restore_dataset_after_transactions(request, owner_engine):  # type: ignore[no-untyped-def]
    """Modules that committed business transactions leave a pristine dataset behind."""
    yield
    name = request.module.__name__.rsplit(".", 1)[-1]
    if name.startswith(("test_m3", "test_m4", "test_m5", "test_acceptance")):
        from app.agents.drafts import get_assistant_store
        from tests.m3 import reset

        get_assistant_store().clear()
        reset(owner_engine)
