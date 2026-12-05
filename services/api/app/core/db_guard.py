"""Startup guard: the API must run as the least-privilege runtime role.

If DATABASE_URL points at the schema owner (or any role that can modify the
append-only tables), the audit trail would no longer be database-protected, so
the application refuses to start.
"""

from __future__ import annotations

from sqlalchemy import Engine, text

APPEND_ONLY = ("audit_events", "inventory_movements", "goods_receipts")


def privilege_violations(engine: Engine) -> list[str]:
    problems: list[str] = []
    with engine.connect() as c:
        role = c.execute(text("SELECT current_user")).scalar()
        attrs = c.execute(text("SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls "
                               "FROM pg_roles WHERE rolname = current_user")).one()
        if any(attrs):
            problems.append(f"role {role!r} has superuser/createrole/createdb/bypassrls")
        for table in APPEND_ONLY:
            exists = c.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": table}).scalar()
            if not exists:
                continue  # not migrated yet: readiness reports that separately
            owner = c.execute(text("SELECT tableowner FROM pg_tables WHERE schemaname='public' "
                                   "AND tablename=:t"), {"t": table}).scalar()
            if c.execute(text("SELECT pg_has_role(current_user, :o, 'USAGE')"), {"o": owner}).scalar():
                problems.append(f"role {role!r} owns or inherits the owner of {table}")
            for priv in ("UPDATE", "DELETE", "TRUNCATE"):
                if c.execute(text("SELECT has_table_privilege(current_user, :t, :p)"),
                             {"t": table, "p": priv}).scalar():
                    problems.append(f"role {role!r} has {priv} on {table}")
    return problems
