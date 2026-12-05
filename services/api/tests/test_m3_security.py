"""Write-side security: role x endpoint matrix, CSRF/Origin, ownership, audit
redaction and database privileges."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from app.services.audit_view import RESTRICTED_KEYS
from tests.conftest import ORIGIN, csrf_headers
from tests.test_m2_hardening import ALLOWED_MUTATIONS

REQUEST = {"material_id": "RM002", "vendor_id": "VEND001", "quantity": "1000", "unit": "KG"}
WRITES = {
    "create": ("/api/purchase-requests", REQUEST),
    "preview": ("/api/purchase-requests/preview", REQUEST),
    "cancel": ("/api/purchase-requests/PR-2026-001/cancel", {"reason": "no longer", "expected_version": 1}),
    "decide": ("/api/approvals/1/decision", {"decision": "approve", "expected_version": 1}),
    "receipt": ("/api/purchase-orders/PO-2026-102/receipts",
                {"quantity": "1", "unit": "KG", "inventory_id": "INV003"}),
    "hold_review": ("/api/sales-orders/SO-2026-204/hold-review",
                    {"decision": "keep_on_hold", "reason": "not yet settled", "hold_token": "0" * 32}),
    "release": ("/api/sales-orders/SO-2026-204/release", {"hold_token": "0" * 32}),
}
# Expected status per role. 409 = authorised, then refused by a business rule.
MATRIX = {
    #           ravi  nadia karan laila imran meera
    "create":      (200, 200, 200, 200, 403, 200),
    "preview":     (200, 200, 200, 200, 403, 200),
    "cancel":      (404, 200, 403, 403, 403, 404),
    "decide":      (403, 403, 200, 403, 403, 403),
    "receipt":     (403, 200, 200, 403, 403, 403),
    "hold_review": (403, 403, 409, 409, 403, 403),
    "release":     (403, 403, 409, 409, 403, 403),
}
PEOPLE = ("ravi", "nadia", "karan", "laila", "imran", "meera")


@pytest.mark.parametrize("operation", sorted(MATRIX))
@pytest.mark.parametrize("who", PEOPLE)
def test_role_by_write_endpoint_matrix(world, who, operation) -> None:
    path, body = WRITES[operation]
    r = getattr(world, who).post(path, body)
    assert r.status_code == MATRIX[operation][PEOPLE.index(who)], r.text


def _paths():  # type: ignore[no-untyped-def]
    concrete = [p for p, _ in WRITES.values()] + [
        "/api/notifications/1/read",
        "/api/assistant/conversations",
        "/api/assistant/conversations/conv_00000000/messages",
        "/api/assistant/conversations/conv_00000000/confirm",
        "/api/assistant/conversations/conv_00000000/cancel",
    ]
    assert len(concrete) == len(ALLOWED_MUTATIONS - {"/api/auth/login", "/api/auth/logout"})
    return concrete


def test_every_write_needs_session_csrf_and_allowed_origin(world) -> None:
    actor = world.karan
    from fastapi.testclient import TestClient

    anonymous = TestClient(world.client.app, base_url="http://testserver")
    bodies = {p: b for p, b in WRITES.values()}
    before = world.count("audit_events", "action='security.csrf_rejected'")
    for path in _paths():
        body = bodies.get(path, {})
        key = {"Idempotency-Key": "matrix-key-0001"}
        assert anonymous.post(path, json=body, headers={**key, "Origin": ORIGIN}).status_code == 401
        no_csrf = actor.http.post(path, json=body, headers={**key, "Origin": ORIGIN})
        assert no_csrf.json()["error"]["code"] == "CSRF_FAILED", path
        wrong = actor.http.post(path, json=body, headers={**key, "Origin": ORIGIN, "X-CSRF-Token": "x" * 43})
        assert wrong.status_code == 403
        foreign = actor.http.post(path, json=body, headers={**csrf_headers(actor.http), **key,
                                                            "Origin": "http://evil.example"})
        assert foreign.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED", path
    assert world.count("audit_events", "action='security.csrf_rejected'") - before == 2 * len(_paths())
    assert world.count("purchase_requests") == 4 and world.count("goods_receipts") == 0


def test_no_route_creates_a_purchase_order_directly(world) -> None:
    for actor in (world.karan, world.laila, world.imran):
        assert actor.post("/api/purchase-orders", {"material_id": "RM002"}).status_code == 405


def test_responses_are_not_cacheable(world) -> None:
    r = world.ravi.request()
    assert r.headers["Cache-Control"] == "no-store"
    assert world.ravi.get("/api/notifications").headers["Cache-Control"] == "no-store"


# ---- notifications ----------------------------------------------------------------------------

def test_notifications_are_private_and_markable(world) -> None:
    world.ravi.request()
    mine = world.karan.get("/api/notifications").json()
    assert mine["unread"] == 1 and "SIMULATED" in mine["integration_notice"]
    assert {m["channel"] for m in mine["simulated_outbox"]} == {"EMAIL", "TEAMS"}
    nid = mine["items"][0]["notification_id"]
    for other in (world.ravi, world.laila, world.imran):
        listing = other.get("/api/notifications").json()
        assert listing["items"] == [] and listing["simulated_outbox"] == []
        assert other.post(f"/api/notifications/{nid}/read").status_code == 404
    assert world.one("SELECT read_at FROM notifications WHERE notification_id=:n", n=nid) is None
    first = world.karan.post(f"/api/notifications/{nid}/read").json()
    assert first["read_at"] and world.karan.post(f"/api/notifications/{nid}/read").json() == first
    assert world.karan.get("/api/notifications?unread_only=true").json()["items"] == []
    assert world.karan.post("/api/notifications/99999999999999999999/read").status_code == 422


def test_no_amounts_reach_notifications_or_outbox(world) -> None:
    pr = world.ravi.request("RM005", "VEND003", "2000").json()["pr_id"]
    world.karan.decide(pr)
    world.laila.decide(pr)
    blob = " ".join(str(r) for r in world.sql(
        "SELECT title || ' ' || coalesce(body,'') FROM notifications UNION ALL "
        "SELECT subject || payload::text FROM outbound_messages"))
    assert "37500" not in blob.replace(",", "") and "18.75" not in blob


# ---- audit viewer -------------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["ravi", "nadia", "karan", "meera"])
def test_audit_viewer_is_restricted(world, who) -> None:
    assert getattr(world, who).get("/api/audit").status_code == 403


def test_ts08_audit_trail_and_admin_redaction(world) -> None:
    pr = world.ravi.request("RM005", "VEND003", "2000").json()["pr_id"]
    world.karan.decide(pr, comment="Within the AED 37,500 budget")
    po = world.laila.decide(pr).json()["purchase_order_id"]
    world.nadia.post(f"/api/purchase-orders/{po}/receipts",
                     {"quantity": "5", "unit": "KG", "inventory_id": "INV005"})
    full = world.laila.get(f"/api/audit?entity_id={pr}&limit=100").json()
    actions = {e["action"] for e in full["items"]}
    assert {"purchase_request.created", "approval.assigned", "approval.approved",
            "approval.activated", "purchase_request.approved"} <= actions
    assert all(e["correlation_id"] and e["occurred_at"] and e["outcome"] for e in full["items"])
    created = next(e for e in full["items"] if e["action"] == "purchase_request.created")
    assert created["details"]["total_value_aed"] == "37500.00" and created["actor"]["id"] == "EMP001"
    admin = world.imran.get("/api/audit?limit=200")
    assert admin.status_code == 200
    assert "37500" not in admin.text.replace(",", "") and "18.75" not in admin.text
    for event in admin.json()["items"]:
        assert not set(event["details"]) & RESTRICTED_KEYS
    redacted = world.imran.get(f"/api/audit?entity_id={pr}&action=approval.approved").json()["items"]
    assert any("comment" in e["withheld_keys"] for e in redacted)
    assert "argon2" not in admin.text and "token" not in admin.text.replace("hold_token", "")
    assert world.laila.get("/api/audit?action=goods_receipt").json()["total"] == 1


# ---- database enforcement ------------------------------------------------------------------------

@pytest.mark.parametrize("statement", [
    "UPDATE audit_events SET outcome='success'", "DELETE FROM audit_events",
    "TRUNCATE audit_events", "UPDATE inventory_movements SET quantity_delta=1",
    "DELETE FROM inventory_movements", "UPDATE goods_receipts SET quantity=1",
    "DELETE FROM goods_receipts", "TRUNCATE goods_receipts",
    "ALTER TABLE customers DISABLE TRIGGER trg_customers_hold_revision",
    "DELETE FROM purchase_orders", "DELETE FROM approval_steps"])
def test_runtime_role_cannot_rewrite_history(world, statement) -> None:
    with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
        with world.app.begin() as c:
            c.execute(text(statement))
