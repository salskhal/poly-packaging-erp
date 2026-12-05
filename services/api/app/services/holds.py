"""BR07: authorised hold review and release (Manager or Finance).

A review decides on one specific hold state, identified by the hold revisions
of the order, its customer and its product. Any of them entering 'On Hold'
again (even with the same values) makes the earlier review stale (risk R20).
Release authorisation never dispatches or completes an order.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.models import Customer, Product, SalesOrder
from app.schemas.workflow import HoldCommandResult, HoldReviewInput, ReleaseInput
from app.services import audit, sales
from app.services.access import not_found
from app.services.auth import AuthContext
from app.services.commands import BusinessError, BusinessTime, check_actor, run_command

DECISIONS = {"authorise_release": "Released", "keep_on_hold": "Kept On Hold"}


def _authorize(db: Session, ctx: AuthContext, resource: str, lock: bool = False) -> None:
    check_actor(db, ctx, Permission.SO_HOLD_REVIEW, resource=resource, human_only=True, lock=lock)


def _locked(db: Session, so_id: str):  # type: ignore[no-untyped-def]
    """Lock order: sales order, customer, product. A concurrent change to any
    hold waits until this transaction ends, and the reverse."""
    so = db.get(SalesOrder, so_id, with_for_update=True, populate_existing=True)
    if so is None:
        raise not_found("sales_order", so_id)
    customer = db.get(Customer, so.customer_id, with_for_update={"read": True},
                      populate_existing=True)
    product = db.get(Product, so.sku, with_for_update={"read": True}, populate_existing=True)
    return so, customer, product


def _refuse(so_id: str, code: str, message: str) -> BusinessError:
    return BusinessError(code, message, entity_type="sales_order", entity_id=so_id,
                         audit_action="sales_order.hold_action_refused")


def review(db: Session, ctx: AuthContext, so_id: str, data: HoldReviewInput, *, key: str | None,
           time: BusinessTime, ttl_hours: int) -> tuple[HoldCommandResult, bool]:
    resource = "sales_orders.hold_review"

    def execute() -> HoldCommandResult:
        so, customer, product = _locked(db, so_id)
        _authorize(db, ctx, resource, lock=True)
        if so.status in sales.CLOSED_SO_STATUSES:
            raise _refuse(so_id, "INVALID_STATE", f"The order is {so.status}")
        holds = sales.underlying_holds(so, customer, product)
        if not holds:
            raise _refuse(so_id, "NOT_ON_HOLD", "Nothing on this order is on hold")
        if data.hold_token != sales.hold_token(so, customer, product):
            raise _refuse(so_id, "HOLD_STATE_CHANGED",
                          "The hold state changed since you reviewed it; reload and review again")
        so.hold_review_decision = DECISIONS[data.decision]
        so.hold_reviewed_by, so.hold_reviewed_at = ctx.employee_id, time.now
        so.hold_review_reason = data.reason
        so.hold_reviewed_snapshot = sales.hold_snapshot(so, customer, product)
        so.version += 1
        audit.record(db, action="sales_order.hold_reviewed", outcome="success",
                     actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                     entity_type="sales_order", entity_id=so_id,
                     details={"decision": so.hold_review_decision,
                              "holds": [c for c, _ in holds],
                              "hold_snapshot": so.hold_reviewed_snapshot,
                              "review_reason": data.reason})
        db.flush()
        return HoldCommandResult(so_id=so_id, status=so.status, version=so.version,
                                 review_state=sales.review_state(so, customer, product))

    return run_command(db, ctx, operation=f"sales_order.hold_review:{so_id}", key=key,
                       payload=data, result_type=HoldCommandResult,
                       authorize=lambda: _authorize(db, ctx, resource), execute=execute,
                       time=time, ttl_hours=ttl_hours, entity_type="sales_order",
                       entity_id=so_id)


def release(db: Session, ctx: AuthContext, so_id: str, data: ReleaseInput, *, key: str | None,
            time: BusinessTime, ttl_hours: int) -> tuple[HoldCommandResult, bool]:
    """Take an order whose own status is On Hold to 'Released'. Requires a current
    authorising review. Holds that come only from the customer or product are
    lifted for this order by the review itself; there is no status to change."""
    resource = "sales_orders.release"

    def execute() -> HoldCommandResult:
        so, customer, product = _locked(db, so_id)
        _authorize(db, ctx, resource, lock=True)
        if so.status != "On Hold":
            raise _refuse(so_id, "ORDER_NOT_ON_HOLD",
                          f"The order status is {so.status}; only an order that is On Hold can be "
                          "released")
        if (so.hold_review_decision != "Released"
                or not sales.review_is_current(so, customer, product)):
            raise _refuse(so_id, "HOLD_REVIEW_REQUIRED",
                          "BR07: release needs a current review that authorises it")
        if data.hold_token != sales.hold_token(so, customer, product):
            raise _refuse(so_id, "HOLD_STATE_CHANGED", "The hold state changed; reload")
        so.status = "Released"
        so.version += 1
        audit.record(db, action="sales_order.released", outcome="success",
                     actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                     entity_type="sales_order", entity_id=so_id,
                     details={"status_from": "On Hold", "status_to": "Released",
                              "reviewed_by": so.hold_reviewed_by,
                              "hold_snapshot": so.hold_reviewed_snapshot})
        db.flush()
        return HoldCommandResult(so_id=so_id, status=so.status, version=so.version,
                                 review_state=sales.review_state(so, customer, product))

    return run_command(db, ctx, operation=f"sales_order.release:{so_id}", key=key, payload=data,
                       result_type=HoldCommandResult,
                       authorize=lambda: _authorize(db, ctx, resource), execute=execute,
                       time=time, ttl_hours=ttl_hours, entity_type="sales_order",
                       entity_id=so_id)
