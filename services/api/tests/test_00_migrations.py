"""Fresh-database migration tests. Named test_00_* so they run first: they
rebuild the test schema from empty before any seeded fixtures are created."""

from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from tests.conftest import SETTINGS, alembic_cfg, drop_everything, migrate

EXPECTED_TABLES = {
    "approval_policies", "approval_steps", "audit_events", "customer_invoices", "customers",
    "department_approvers", "departments", "document_chunks", "documents", "employees",
    "goods_receipts", "idempotency_records", "inventory_balances", "inventory_movements",
    "notifications", "outbound_messages", "production_orders", "products", "purchase_orders",
    "purchase_requests", "raw_materials", "sales_orders", "user_accounts", "user_sessions",
    "vendors",
}
APPEND_ONLY = {"audit_events", "inventory_movements", "goods_receipts"}


def _tables(engine) -> set[str]:
    with engine.connect() as c:
        return set(c.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname='public'")).scalars())


def test_postgres_is_16(owner_engine) -> None:
    with owner_engine.connect() as c:
        assert c.execute(text("SHOW server_version_num")).scalar().startswith("16")


def test_fresh_migration_from_empty_database(owner_engine) -> None:
    drop_everything(owner_engine)
    assert _tables(owner_engine) == set()
    migrate("head")
    assert _tables(owner_engine) == EXPECTED_TABLES | {"alembic_version"}
    # Models and migrations agree (no autogenerate drift).
    command.check(alembic_cfg())


def test_downgrade_to_base_and_back(owner_engine) -> None:
    migrate("base")
    assert _tables(owner_engine) == {"alembic_version"}
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM pg_sequences WHERE schemaname='public'")
                         ).scalar() == 0
    migrate("head")
    assert _tables(owner_engine) == EXPECTED_TABLES | {"alembic_version"}


def _grants(engine, role: str) -> dict[str, set[str]]:
    with engine.connect() as c:
        rows = c.execute(text(
            "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
            "WHERE grantee = :r AND table_schema='public'"), {"r": role}).all()
    out: dict[str, set[str]] = {}
    for t, p in rows:
        out.setdefault(t, set()).add(p)
    return out


def test_runtime_role_privileges_are_least_privilege(owner_engine) -> None:
    grants = _grants(owner_engine, SETTINGS.pp_app_user)
    assert set(grants) == EXPECTED_TABLES | {"alembic_version"}
    for t in APPEND_ONLY:
        assert grants[t] == {"SELECT", "INSERT"}, t
    for t in {"user_sessions", "idempotency_records"}:
        assert grants[t] == {"SELECT", "INSERT", "UPDATE", "DELETE"}, t
    for t in EXPECTED_TABLES - APPEND_ONLY - {"user_sessions", "idempotency_records"}:
        assert grants[t] == {"SELECT", "INSERT", "UPDATE"}, t
    assert all("TRUNCATE" not in p for p in grants.values())
    with owner_engine.connect() as c:
        attrs = c.execute(text("SELECT rolsuper, rolcreaterole, rolcreatedb FROM pg_roles "
                               "WHERE rolname=:r"), {"r": SETTINGS.pp_app_user}).one()
    assert tuple(attrs) == (False, False, False)


@pytest.mark.parametrize("stmt", [
    "UPDATE audit_events SET action = 'tampered'",
    "DELETE FROM audit_events",
    "UPDATE inventory_movements SET quantity_delta = 1",
    "DELETE FROM inventory_movements",
    "DELETE FROM goods_receipts",
    "TRUNCATE audit_events",
    "DELETE FROM purchase_requests",
    "CREATE TABLE should_not_exist (id int)",
    "DROP TABLE audit_events",
])
def test_runtime_role_cannot_tamper(app_engine, stmt: str) -> None:
    with app_engine.connect() as c, pytest.raises(ProgrammingError) as exc:
        c.execute(text(stmt))
    assert "permission denied" in str(exc.value).lower() or "must be owner" in str(exc.value).lower()
