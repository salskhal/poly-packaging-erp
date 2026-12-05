"""Idempotency and concurrency on separate PostgreSQL connections."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.schemas.workflow import DecisionInput, PurchaseRequestInput, ReceiptInput
from app.services import approvals, purchasing, receiving
from app.services.commands import BusinessError
from tests.m3 import RECEIVING, TTL, bt, ctx_for, in_parallel, new_key

TZ = __import__("zoneinfo").ZoneInfo("Asia/Dubai")


def _code(r) -> str:  # type: ignore[no-untyped-def]
    return r.json()["error"]["code"]


def _submit(world, employee: str, quantity: str, key: str):  # type: ignore[no-untyped-def]
    ctx = ctx_for(world.app, employee)
    data = PurchaseRequestInput(material_id="RM002", vendor_id="VEND001", quantity=quantity, unit="KG")

    def job():  # type: ignore[no-untyped-def]
        with world.session() as db:
            return purchasing.submit(db, ctx, data, key=key, time=bt(), tz=TZ, ttl_hours=TTL)

    return job


def _split(results):  # type: ignore[no-untyped-def]
    ok = [r for r in results if not isinstance(r, Exception)]
    bad = [r for r in results if isinstance(r, Exception)]
    assert all(isinstance(b, BusinessError) for b in bad), bad
    return ok, bad


# ---- idempotency --------------------------------------------------------------------------------

def test_replay_returns_original_without_re_executing(world) -> None:
    first = world.ravi.request(key="retry-key-0001")
    again = world.ravi.request(key="retry-key-0001", quantity="1000.000")  # same canonical payload
    assert first.json() == again.json() and again.headers["Idempotent-Replay"] == "true"
    assert "Idempotent-Replay" not in first.headers
    assert world.count("purchase_requests") == 5 and world.count("notifications") == 1


def test_key_reuse_with_other_payload_or_operation_is_refused(world) -> None:
    world.karan.request(key="shared-key-0001")
    r = world.karan.request(key="shared-key-0001", quantity="2")
    assert (r.status_code, _code(r)) == (409, "IDEMPOTENCY_KEY_REUSED")
    r = world.karan.decide("PR-2026-001", key="shared-key-0001")
    assert _code(r) == "IDEMPOTENCY_KEY_REUSED"
    assert world.count("purchase_orders") == 3


def test_keys_are_bound_to_the_user(world) -> None:
    a = world.ravi.request(key="same-key-000001").json()["pr_id"]
    b = world.meera.request(key="same-key-000001").json()["pr_id"]
    assert a != b


@pytest.mark.parametrize("key", [None, "short", "x" * 101, "bad key with space"])
def test_idempotency_key_is_required_and_validated(world, key) -> None:
    from tests.conftest import csrf_headers

    actor = world.ravi
    headers = csrf_headers(actor.http)
    if key is not None:
        headers["Idempotency-Key"] = key
    r = actor.http.post("/api/purchase-requests", headers=headers, json={
        "material_id": "RM002", "vendor_id": "VEND001", "quantity": "5", "unit": "KG"})
    assert (r.status_code, _code(r)) == (422, "IDEMPOTENCY_KEY_REQUIRED")


def test_replay_rechecks_authorisation(world) -> None:
    pr = world.ravi.request().json()["pr_id"]
    step = world.one("SELECT step_id FROM approval_steps WHERE pr_id=:p", p=pr)
    body = {"decision": "approve", "comment": None, "expected_version": 1}
    karan = world.karan
    first = karan.post(f"/api/approvals/{step}/decision", body, key="decide-key-0001")
    replay = karan.post(f"/api/approvals/{step}/decision", body, key="decide-key-0001")
    assert (first.status_code, replay.status_code) == (200, 200)
    assert replay.headers["Idempotent-Replay"] == "true" and replay.json() == first.json()
    world.sql("UPDATE employees SET app_role='EMPLOYEE' WHERE employee_id='EMP003'")
    r = karan.post(f"/api/approvals/{step}/decision", body, key="decide-key-0001")
    assert r.status_code == 403 and world.count("purchase_orders", "purchase_request_id IS NOT NULL") == 1


def test_decision_and_receipt_retries_execute_once(world) -> None:
    pr = world.ravi.request().json()["pr_id"]
    step = world.one("SELECT step_id FROM approval_steps WHERE pr_id=:p", p=pr)
    body = {"decision": "approve", "comment": None, "expected_version": 1}
    a, b = (world.karan.post(f"/api/approvals/{step}/decision", body, key="decide-key-0002") for _ in range(2))
    assert a.json() == b.json() and b.headers["Idempotent-Replay"] == "true"
    po = a.json()["purchase_order_id"]
    receipt = {"quantity": "400", "unit": "KG", "inventory_id": "INV002"}
    c, d = (world.nadia.post(f"/api/purchase-orders/{po}/receipts", receipt, key="receipt-key-001") for _ in range(2))
    assert c.json() == d.json() and world.count("goods_receipts") == 1
    assert world.stock("INV002") == Decimal("1250")


def test_expired_key_executes_again_but_business_rules_still_apply(world) -> None:
    world.ravi.request(key="expiry-key-0001")
    world.pin("2026-12-20T10:00:00+04:00")
    r = world.ravi.request(key="expiry-key-0001")
    assert _code(r) == "DUPLICATE_SUSPECTED"  # BR06 is independent of idempotency


# ---- concurrency (real PostgreSQL, separate connections) ---------------------------------------

@pytest.mark.parametrize("round_", range(4))
def test_concurrent_identical_submissions_create_one_request(world, round_) -> None:
    results = in_parallel(*[_submit(world, "EMP001", "777", new_key()) for _ in range(5)])
    ok, bad = _split(results)
    assert len(ok) == 1 and {b.code for b in bad} == {"DUPLICATE_SUSPECTED"}
    assert world.count("purchase_requests", "quantity=777") == 1
    assert world.count("approval_steps", f"pr_id='{ok[0][0].pr_id}'") == 1


def test_concurrent_retries_with_one_key(world) -> None:
    results = in_parallel(*[_submit(world, "EMP001", "555", "concurrent-key-01") for _ in range(5)])
    ok, bad = _split(results)
    assert not bad and len({r.pr_id for r, _ in ok}) == 1
    assert sorted(replayed for _, replayed in ok) == [False, True, True, True, True]
    assert world.count("purchase_requests", "quantity=555") == 1


def test_advisory_lock_prevents_duplicates_without_the_index(world, owner_engine) -> None:
    """With the partial index removed, the advisory lock and the in-transaction
    check alone must still allow exactly one of several identical submissions."""
    world.sql("DROP INDEX uq_purchase_requests_open_duplicate")
    try:
        ok, bad = _split(in_parallel(*[_submit(world, "EMP001", "888", new_key()) for _ in range(5)]))
        assert len(ok) == 1 and len(bad) == 4
    finally:
        world.sql("CREATE UNIQUE INDEX uq_purchase_requests_open_duplicate ON purchase_requests "
                  "(requester_id, vendor_id, material_id, quantity) WHERE status IN "
                  "('Pending Manager Approval','Pending Finance Approval','Pending Senior Approval',"
                  "'Approval Blocked')")


def test_partial_unique_index_is_a_backstop(world) -> None:
    with pytest.raises(IntegrityError):
        world.sql("INSERT INTO purchase_requests (pr_id, request_date, requester_id, vendor_id, "
                  "material_id, quantity, unit, total_value_aed, status, source_channel, record_source) "
                  "SELECT 'PR-X', request_date, requester_id, vendor_id, material_id, quantity, unit, "
                  "total_value_aed, status, source_channel, record_source FROM purchase_requests "
                  "WHERE pr_id='PR-2026-001'")


@pytest.mark.parametrize("round_", range(4))
def test_concurrent_final_decisions_create_one_po(world, round_) -> None:
    ctx = ctx_for(world.app, "EMP003")
    step = world.one("SELECT step_id FROM approval_steps WHERE pr_id='PR-2026-001'")

    def job(decision: str):  # type: ignore[no-untyped-def]
        def run():  # type: ignore[no-untyped-def]
            with world.session() as db:
                return approvals.decide(db, ctx, step, DecisionInput(
                    decision=decision, comment="c", expected_version=1),
                    key=new_key(), time=bt(), ttl_hours=TTL)
        return run

    ok, bad = _split(in_parallel(job("approve"), job("approve"), job("approve"), job("reject")))
    assert len(ok) == 1 and len(bad) == 3
    pos = world.count("purchase_orders", "purchase_request_id='PR-2026-001'")
    assert pos == (1 if ok[0][0].decision == "approve" else 0)


def test_second_po_for_a_request_is_impossible_in_the_database(world) -> None:
    world.karan.decide("PR-2026-001")
    with pytest.raises(IntegrityError):
        world.sql("INSERT INTO purchase_orders (po_id, po_date, purchase_request_id, vendor_id, "
                  "material_id, quantity, unit, total_value_aed, quantity_received, "
                  "quantity_received_basis, status, record_source) SELECT 'PO-X', po_date, "
                  "purchase_request_id, vendor_id, material_id, quantity, unit, total_value_aed, 0, "
                  "'goods_receipts', 'Open', 'application' FROM purchase_orders "
                  "WHERE purchase_request_id='PR-2026-001'")


@pytest.mark.parametrize("round_", range(4))
def test_concurrent_receipts_never_over_receive(world, round_) -> None:
    ctx = ctx_for(world.app, "EMP002")

    def job():  # type: ignore[no-untyped-def]
        with world.session() as db:
            return receiving.post_receipt(db, ctx, "PO-2026-102", ReceiptInput(
                quantity="80", unit="KG", inventory_id="INV003"), key=new_key(), time=bt(),
                ttl_hours=TTL, receiving_departments=RECEIVING)

    ok, bad = _split(in_parallel(job, job, job, job, job))  # 200 outstanding: only two fit
    assert len(ok) == 2 and {b.code for b in bad} == {"OVER_RECEIPT"}
    assert world.stock("INV003") == Decimal("340")
    assert world.one("SELECT quantity_received FROM purchase_orders WHERE po_id='PO-2026-102'") == 160
    assert world.ledger_mismatches() == []


def test_concurrent_receipts_of_two_orders_into_one_balance(world) -> None:
    a = world.karan.decide(world.ravi.request("RM005", "VEND003", "100").json()["pr_id"]).json()
    b = world.karan.decide(world.meera.request("RM005", "VEND003", "100").json()["pr_id"]).json()
    ctx = ctx_for(world.app, "EMP002")

    def job(po: str):  # type: ignore[no-untyped-def]
        def run():  # type: ignore[no-untyped-def]
            with world.session() as db:
                return receiving.post_receipt(db, ctx, po, ReceiptInput(
                    quantity="100", unit="KG", inventory_id="INV005"), key=new_key(), time=bt(),
                    ttl_hours=TTL, receiving_departments=RECEIVING)
        return run

    ok, bad = _split(in_parallel(job(a["purchase_order_id"]), job(b["purchase_order_id"])))
    assert len(ok) == 2 and world.stock("INV005") == Decimal("720")
    assert world.ledger_mismatches() == []
