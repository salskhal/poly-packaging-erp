"""Helpers for the M3 transactional tests (isolated test database only).

Every test starts from a freshly imported dataset because commands commit.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import count

from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.clock import FixedClock, get_clock
from app.core.permissions import permissions_for
from app.core.security import hash_password
from app.services.auth import AuthContext
from app.services.commands import BusinessTime
from tests.conftest import csrf_headers, login, q, seed_all, truncate_all

NOW = "2026-12-05T10:00:00+04:00"
TTL = 168
RECEIVING = frozenset({"PROCUREMENT"})
USERS = {"ravi": "EMP001", "nadia": "EMP002", "karan": "EMP003", "laila": "EMP004",
         "imran": "EMP005", "meera": "EMP006"}
_keys = count(1)


def new_key() -> str:
    return f"test-{uuid.uuid4().hex[:12]}-{next(_keys)}"


def reset(owner_engine: Engine) -> None:
    truncate_all(owner_engine)
    seed_all(owner_engine)


def bt(iso: str = NOW) -> BusinessTime:
    now = datetime.fromisoformat(iso)
    from zoneinfo import ZoneInfo

    return BusinessTime(now=now, today=now.astimezone(ZoneInfo("Asia/Dubai")).date())


def ctx_for(engine: Engine, employee_id: str) -> AuthContext:
    """A real account's context, as authentication would build it."""
    row = q(engine, "SELECT u.user_id, e.full_name, e.email, e.department_code, e.app_role "
                    "FROM employees e JOIN user_accounts u USING (employee_id) "
                    "WHERE e.employee_id = :e", e=employee_id)[0]
    return AuthContext(user_id=row[0], session_id=uuid.uuid4(), employee_id=employee_id,
                       full_name=row[1], email=row[2], department_code=row[3], role=row[4],
                       source_role=None, permissions=permissions_for(row[4]),
                       session_expires_at=datetime.now(UTC), csrf_token_hash="")


def add_employee(engine: Engine, employee_id: str, role: str, department: str) -> None:
    """Test-only account. The demo dataset deliberately has no senior approver."""
    email = f"{employee_id.lower()}@test.example"
    q(engine, "INSERT INTO employees (employee_id, full_name, department_code, app_role, email, "
              "status, record_source) VALUES (:i, :n, :d, :r, :e, 'Active', 'application')",
      i=employee_id, n=f"Fixture {role}", d=department, r=role, e=email)
    q(engine, "INSERT INTO user_accounts (employee_id, username, password_hash, record_source) "
              "VALUES (:i, :e, :h, 'application')", i=employee_id, e=email,
      h=hash_password("Fixture-Only-Passw0rd!"))


class Actor:
    def __init__(self, http: TestClient) -> None:
        self.http = http

    def get(self, path: str):  # type: ignore[no-untyped-def]
        return self.http.get(path)

    def post(self, path: str, body: dict | None = None, *, key: str | None = None,
             headers: dict | None = None):  # type: ignore[no-untyped-def]
        h = csrf_headers(self.http) if headers is None else dict(headers)
        h["Idempotency-Key"] = key or new_key()
        return self.http.post(path, json=body if body is not None else {}, headers=h)

    def request(self, material="RM002", vendor="VEND001", quantity="1000", unit="KG", **kw):  # type: ignore[no-untyped-def]
        key = kw.pop("key", None)
        return self.post("/api/purchase-requests",
                         {"material_id": material, "vendor_id": vendor, "quantity": quantity,
                          "unit": unit, **kw}, key=key)

    def decide(self, pr_id: str, decision: str = "approve", comment: str | None = None,
               key: str | None = None):  # type: ignore[no-untyped-def]
        """Decide the step of ``pr_id`` assigned to this actor."""
        pr = self.get(f"/api/purchase-requests/{pr_id}").json()
        me = self.get("/api/auth/me").json()
        me_id = me.get("user", me)["employee_id"]
        mine = [s for s in pr["approval_steps"] if s["approver"] and s["approver"]["id"] == me_id]
        step = next((s for s in mine if s["status"] == "Pending"), mine[0])
        return self.post(f"/api/approvals/{step['step_id']}/decision",
                         {"decision": decision, "comment": comment,
                          "expected_version": pr["version"]}, key=key)


class World:
    def __init__(self, client: TestClient, owner: Engine, app: Engine) -> None:
        self.client, self.owner, self.app = client, owner, app
        self._actors: dict[str, Actor] = {}
        self.clock = FixedClock(datetime.fromisoformat(NOW))
        client.app.dependency_overrides[get_clock] = lambda: self.clock  # type: ignore[attr-defined]

    def pin(self, iso: str) -> None:
        """Move the clock; sessions are re-established because they follow it."""
        self.clock = FixedClock(datetime.fromisoformat(iso))
        clock = self.clock
        self.client.app.dependency_overrides[get_clock] = lambda: clock  # type: ignore[attr-defined]
        self._actors.clear()

    def __getattr__(self, name: str) -> Actor:
        if name not in USERS:
            raise AttributeError(name)
        return self.actor(f"{name}@polypack.example")

    def actor(self, username: str, password: str = "") -> Actor:
        if username not in self._actors:
            http = TestClient(self.client.app, base_url="http://testserver")
            r = login(http, username, password)
            assert r.status_code == 200, r.text
            self._actors[username] = Actor(http)
        return self._actors[username]

    def sql(self, text: str, **p):  # type: ignore[no-untyped-def]
        return q(self.owner, text, **p)

    def one(self, text: str, **p):  # type: ignore[no-untyped-def]
        return self.sql(text, **p)[0][0]

    def count(self, table: str, where: str = "true") -> int:
        return self.one(f"SELECT count(*) FROM {table} WHERE {where}")

    def stock(self, inventory_id: str) -> Decimal:
        return self.one("SELECT on_hand_qty FROM inventory_balances WHERE inventory_id = :i",
                        i=inventory_id)

    def ledger_mismatches(self) -> list:
        return self.sql(
            "SELECT b.inventory_id, b.on_hand_qty, coalesce(sum(m.quantity_delta), 0) "
            "FROM inventory_balances b LEFT JOIN inventory_movements m USING (inventory_id) "
            "GROUP BY 1, 2 HAVING b.on_hand_qty <> coalesce(sum(m.quantity_delta), 0)")

    def session(self) -> Session:
        return Session(self.app, autoflush=False, expire_on_commit=False)


def in_parallel(*jobs):  # type: ignore[no-untyped-def]
    """Run callables(session_factory-free) simultaneously; return results or exceptions."""
    barrier = threading.Barrier(len(jobs))
    out: list = [None] * len(jobs)

    def run(i, job):  # type: ignore[no-untyped-def]
        barrier.wait(timeout=20)
        try:
            out[i] = job()
        except Exception as exc:  # collected for assertions
            out[i] = exc

    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads), "deadlocked test threads"
    return out


def fail_inserts(engine: Engine, table: str):  # type: ignore[no-untyped-def]
    """Real database fault: every insert into ``table`` raises until undone."""
    q(engine, "CREATE OR REPLACE FUNCTION pp_test_fail() RETURNS trigger LANGUAGE plpgsql AS "
              "$$ BEGIN RAISE EXCEPTION 'injected fault'; END $$")
    q(engine, f"CREATE TRIGGER pp_test_fail BEFORE INSERT ON {table} "
              "FOR EACH ROW EXECUTE FUNCTION pp_test_fail()")

    def undo() -> None:
        q(engine, f"DROP TRIGGER IF EXISTS pp_test_fail ON {table}")

    return undo


__all__ = ["Actor", "NOW", "RECEIVING", "TTL", "USERS", "World", "add_employee", "bt", "ctx_for",
           "date", "fail_inserts", "in_parallel", "new_key", "reset"]
