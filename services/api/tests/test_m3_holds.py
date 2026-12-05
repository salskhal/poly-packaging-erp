"""BR07 authorised hold review and release, including the R20 stale-review cases."""

from __future__ import annotations

import threading
import time as _time

import pytest
from sqlalchemy import text

from app.schemas.workflow import HoldReviewInput
from app.services import holds
from app.services.commands import BusinessError
from tests.m3 import TTL, bt, ctx_for, new_key

SO = "SO-2026-204"  # order, customer CUST005 and product SKU005 are all On Hold
REASON = "Credit reviewed with the customer"


def _code(r) -> str:  # type: ignore[no-untyped-def]
    return r.json()["error"]["code"]


def _so(actor, so: str = SO) -> dict:  # type: ignore[no-untyped-def]
    return actor.get(f"/api/sales-orders/{so}").json()


def _review(actor, decision="authorise_release", so: str = SO, token=None, **kw):  # type: ignore[no-untyped-def]
    token = token or _so(actor, so)["hold"]["hold_token"]
    return actor.post(f"/api/sales-orders/{so}/hold-review",
                      {"decision": decision, "reason": REASON, "hold_token": token}, **kw)


def _release(actor, so: str = SO, token=None):  # type: ignore[no-untyped-def]
    token = token or _so(actor, so)["hold"]["hold_token"] or "0" * 32
    return actor.post(f"/api/sales-orders/{so}/release", {"hold_token": token})


def _blocked(world, so: str = SO) -> bool:  # type: ignore[no-untyped-def]
    return _so(world.laila, so)["attention"]["is_blocked"]


def _month(world) -> dict:  # type: ignore[no-untyped-def]
    month = world.one("SELECT to_char(order_date,'YYYY-MM') FROM sales_orders WHERE so_id=:s", s=SO)
    return world.laila.get(f"/api/reports/monthly-sales?month={month}").json()


def _month_on_hold(world) -> bool:  # type: ignore[no-untyped-def]
    return next(o["on_hold"] for o in _month(world)["orders"] if o["so_id"] == SO)


@pytest.mark.parametrize("who", ["ravi", "nadia", "meera", "imran"])
def test_only_manager_or_finance_can_review_or_release(world, who) -> None:
    token = _so(world.laila)["hold"]["hold_token"]
    actor = getattr(world, who)
    view = _so(actor)["hold"]
    assert view["can_review"] is False and view["hold_token"] is None and view["last_review_reason"] is None
    assert _review(actor, token=token).status_code == 403
    assert _release(actor, token=token).status_code == 403
    assert world.one("SELECT hold_review_decision FROM sales_orders WHERE so_id=:s", s=SO) is None
    assert world.count("audit_events", "action='authz.permission_denied' AND entity_id='SO-2026-204'") == 2


def test_release_requires_a_review_first(world) -> None:
    r = _release(world.karan)
    assert (r.status_code, _code(r)) == (409, "HOLD_REVIEW_REQUIRED")
    assert _so(world.karan)["status"] == "On Hold" and _blocked(world)


def test_kept_on_hold_review_leaves_the_order_blocked(world) -> None:
    r = _review(world.karan, "keep_on_hold")
    assert r.status_code == 200 and r.json()["review_state"] == "KEPT_ON_HOLD"
    assert _blocked(world) and _month_on_hold(world)
    assert _code(_release(world.karan)) == "HOLD_REVIEW_REQUIRED"


def test_review_then_release_is_two_distinct_steps(world) -> None:
    r = _review(world.laila)
    assert r.json() == {"so_id": SO, "status": "On Hold", "review_state": "RELEASE_AUTHORISED", "version": 2}
    view = _so(world.laila)
    assert view["status"] == "On Hold" and view["hold"]["release_available"] is True
    # Customer and product holds are lifted by the review; the order status still blocks.
    assert [x["code"] for x in view["attention"]["reasons"] if x["category"] == "BLOCKED"] == ["ORDER_ON_HOLD"]
    done = _release(world.karan)
    assert done.status_code == 200 and done.json()["status"] == "Released"
    after = _so(world.laila)
    assert after["status"] == "Released" and after["attention"]["is_blocked"] is False
    assert not _month_on_hold(world)
    # Releasing neither dispatches nor completes the order.
    assert after["attention"]["requires_attention"] is True
    assert world.count("audit_events", "action IN ('sales_order.hold_reviewed','sales_order.released')") == 2


@pytest.mark.parametrize(("table", "key", "value"), [
    ("customers", "customer_id", "CUST005"), ("products", "sku", "SKU005"),
    ("sales_orders", "so_id", SO)])
def test_reapplying_an_identical_hold_invalidates_the_review(world, table, key, value) -> None:
    """R20: remove and re-apply the same hold; the old authority must not return."""
    _review(world.laila)
    _release(world.laila)
    assert not _blocked(world)
    other = "Released" if table == "sales_orders" else "Active"
    world.sql(f"UPDATE {table} SET status=:s WHERE {key}=:v", s=other, v=value)
    world.sql(f"UPDATE {table} SET status='On Hold' WHERE {key}=:v", v=value)
    view = _so(world.laila)
    assert view["hold"]["review_state"] == "REVIEW_STALE" and view["attention"]["is_blocked"]
    assert view["hold"]["release_available"] is False and _month_on_hold(world)
    if view["status"] == "On Hold":
        assert _code(_release(world.laila)) == "HOLD_REVIEW_REQUIRED"
    assert _review(world.laila).status_code == 200  # a fresh review works


def test_new_hold_after_release_needs_fresh_review(world) -> None:
    world.sql("UPDATE products SET status='Active' WHERE sku='SKU005'")
    _review(world.laila)
    _release(world.laila)
    assert not _blocked(world)
    world.sql("UPDATE products SET status='On Hold' WHERE sku='SKU005'")
    assert _blocked(world)


def test_hold_revision_cannot_be_forged_by_the_runtime_role(world) -> None:
    before = world.one("SELECT hold_revision FROM customers WHERE customer_id='CUST005'")
    with world.app.begin() as c:
        c.execute(text("UPDATE customers SET hold_revision = 999 WHERE customer_id='CUST005'"))
    assert world.one("SELECT hold_revision FROM customers WHERE customer_id='CUST005'") == before


def test_stale_token_is_refused(world) -> None:
    token = _so(world.laila)["hold"]["hold_token"]
    world.sql("UPDATE customers SET status='Active' WHERE customer_id='CUST005'")
    world.sql("UPDATE customers SET status='On Hold' WHERE customer_id='CUST005'")
    r = _review(world.laila, token=token)
    assert (r.status_code, _code(r)) == (409, "HOLD_STATE_CHANGED")
    assert world.one("SELECT hold_review_decision FROM sales_orders WHERE so_id=:s", s=SO) is None


def test_orders_without_a_hold_cannot_be_reviewed(world) -> None:
    r = world.laila.post("/api/sales-orders/SO-2026-201/hold-review", {
        "decision": "authorise_release", "reason": REASON, "hold_token": "0" * 32})
    assert _code(r) == "NOT_ON_HOLD"
    assert _release(world.laila, "SO-2026-201").status_code == 409
    assert world.laila.post("/api/sales-orders/SO-NOPE/release", {"hold_token": "0" * 32}).status_code == 404


def test_concurrent_hold_change_cannot_authorise_the_wrong_state(world) -> None:
    """A hold change that is in flight while a review is submitted wins the lock;
    the review then sees the new state and refuses."""
    token = _so(world.laila)["hold"]["hold_token"]
    ctx = ctx_for(world.app, "EMP004")
    outcome: list = []
    conn = world.owner.connect()
    tx = conn.begin()
    conn.execute(text("UPDATE customers SET status='Active' WHERE customer_id='CUST005'"))
    conn.execute(text("UPDATE customers SET status='On Hold' WHERE customer_id='CUST005'"))

    def attempt() -> None:
        with world.session() as db:
            try:
                outcome.append(holds.review(db, ctx, SO, HoldReviewInput(
                    decision="authorise_release", reason=REASON, hold_token=token),
                    key=new_key(), time=bt(), ttl_hours=TTL))
            except BusinessError as exc:
                outcome.append(exc)

    t = threading.Thread(target=attempt)
    t.start()
    _time.sleep(0.7)
    assert t.is_alive(), "the review should be waiting on the customer row lock"
    tx.commit()
    conn.close()
    t.join(timeout=30)
    assert isinstance(outcome[0], BusinessError) and outcome[0].code == "HOLD_STATE_CHANGED"
    assert world.one("SELECT hold_review_decision FROM sales_orders WHERE so_id=:s", s=SO) is None
