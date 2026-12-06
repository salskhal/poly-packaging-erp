"""Goods receipt posting: receipt, ledger movement, balance and PO in one
transaction. Stock never changes on approval or on PO creation.

Operational scope (decision L6): ``receipt:create`` AND membership of a
configured receiving department (default PROCUREMENT). Seeing a purchase order
is not enough to receive against it.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.models import (
    GoodsReceipt,
    InventoryBalance,
    InventoryMovement,
    PurchaseOrder,
    PurchaseRequest,
)
from app.schemas.procurement import ReceivingDestination, ReceivingInfo
from app.schemas.workflow import Issue, ReceiptInput, ReceiptResult
from app.services import audit
from app.services.access import not_found
from app.services.auth import AuthContext
from app.services.commands import BusinessError, BusinessTime, check_actor, run_command
from app.services.inventory import OPEN_PO_STATUSES
from app.services.notifications import notify
from app.services.purchasing import quantity_issue

RESOURCE = "goods_receipts.create"


def scope_problem(ctx: AuthContext, department: str,
                  receiving_departments: frozenset[str]) -> str | None:
    if ctx.actor_type != "human" or not ctx.has(Permission.RECEIPT_CREATE):
        return "Your role cannot post goods receipts."
    if department not in receiving_departments:
        return ("Goods receipts are posted by the receiving department(s): "
                f"{', '.join(sorted(receiving_departments))}.")
    return None


def order_problem(po: PurchaseOrder) -> Issue | None:
    if po.status not in OPEN_PO_STATUSES:
        return Issue(code="PO_NOT_RECEIVABLE",
                     message=f"{po.po_id} is {po.status}; nothing can be received against it.")
    if po.quantity_received is None:
        return Issue(code="RECEIVED_QUANTITY_UNKNOWN", message=(
            f"{po.po_id}: the historical received quantity is not recorded in the source, so the "
            "outstanding quantity is unknown. Receipts stay blocked until an authorised "
            "reconciliation establishes it (decision D9)."))
    return None


def receiving_info(db: Session, ctx: AuthContext, po: PurchaseOrder,
                   receiving_departments: frozenset[str]) -> ReceivingInfo:
    """What the caller could do with this PO (display aid; posting revalidates)."""
    problem = order_problem(po)
    reason = (problem.message if problem
              else scope_problem(ctx, ctx.department_code, receiving_departments))
    destinations = []
    if reason is None:
        destinations = [ReceivingDestination(
            inventory_id=b.inventory_id, warehouse=b.warehouse, unit=b.unit,
            on_hand_quantity=b.on_hand_qty)
            for b in db.scalars(select(InventoryBalance)
                                .where(InventoryBalance.material_id == po.material_id,
                                       InventoryBalance.unit == po.unit)
                                .order_by(InventoryBalance.warehouse))]
        if not destinations:
            reason = "No inventory balance in the order's unit exists for this material."
    return ReceivingInfo(can_receive=reason is None, reason=reason, destinations=destinations)


def post_receipt(db: Session, ctx: AuthContext, po_id: str, data: ReceiptInput, *,
                 key: str | None, time: BusinessTime, ttl_hours: int,
                 receiving_departments: frozenset[str]) -> tuple[ReceiptResult, bool]:

    def authorize(lock: bool = False) -> None:
        emp = check_actor(db, ctx, Permission.RECEIPT_CREATE, resource=RESOURCE, human_only=True,
                          lock=lock)
        why = scope_problem(ctx, emp.department_code, receiving_departments)
        if why:
            raise BusinessError("NOT_RECEIVING_STAFF", why, status_code=403,
                                audit_action="authz.permission_denied",
                                audit_details={"resource": RESOURCE},
                                entity_type="purchase_order", entity_id=po_id)

    def execute() -> ReceiptResult:
        # Lock order: purchase order, then inventory balance.
        po = db.get(PurchaseOrder, po_id, with_for_update=True, populate_existing=True)
        if po is None:
            raise not_found("purchase_order", po_id)
        authorize(lock=True)

        def refuse(code: str, message: str, status: int = 409) -> BusinessError:
            return BusinessError(code, message, status_code=status, entity_type="purchase_order",
                                 entity_id=po_id, audit_action="goods_receipt.refused",
                                 audit_details={"quantity": str(data.quantity),
                                                "inventory_id": data.inventory_id})

        # Durable deduplication (R21), checked under the PO row lock and backed by
        # uq_goods_receipts_po_operation_key: the idempotency record may have
        # expired, the receipt row has not.
        prior = db.scalar(select(GoodsReceipt).where(GoodsReceipt.po_id == po_id,
                                                     GoodsReceipt.received_by == ctx.employee_id,
                                                     GoodsReceipt.operation_key == key))
        if prior is not None:
            raise BusinessError(
                "RECEIPT_ALREADY_POSTED",
                f"This goods receipt was already posted against {po_id} as receipt "
                f"{prior.receipt_id}; it was not posted again.",
                status_code=409, entity_type="purchase_order", entity_id=po_id,
                details={"receipt_id": prior.receipt_id,
                         "quantity": format(prior.quantity.normalize(), "f"),
                         "received_at": prior.received_at.isoformat()},
                audit_action="goods_receipt.duplicate_prevented",
                audit_details={"existing_receipt_id": prior.receipt_id,
                               "basis": "operation_key"})

        problem = order_problem(po)
        if problem:
            raise refuse(problem.code, problem.message)
        invalid = quantity_issue(data.quantity)
        if invalid:
            raise refuse("INVALID_QUANTITY", invalid, 422)
        if data.unit.upper() != po.unit.upper():
            raise refuse("UNIT_MISMATCH", f"{po_id} is ordered in {po.unit}, not {data.unit}", 422)
        received = po.quantity_received
        assert received is not None
        outstanding = po.quantity - received
        if data.quantity > outstanding:
            raise refuse("OVER_RECEIPT",
                         f"Only {outstanding.normalize():f} {po.unit} are outstanding")
        balance = db.get(InventoryBalance, data.inventory_id, with_for_update=True,
                         populate_existing=True)
        if balance is None or balance.material_id != po.material_id or balance.unit != po.unit:
            raise refuse("INVALID_DESTINATION", "The destination must be an existing inventory "
                         "balance of the ordered material in the order's unit", 422)

        receipt = GoodsReceipt(
            po_id=po_id, inventory_id=balance.inventory_id, quantity=data.quantity,
            received_by=ctx.employee_id, received_at=time.now, notes=data.notes or None,
            operation_key=key, record_source="application", created_at=time.now)
        db.add(receipt)
        db.flush()
        new_balance = balance.on_hand_qty + data.quantity
        db.add(InventoryMovement(
            inventory_id=balance.inventory_id, movement_type="GOODS_RECEIPT",
            quantity_delta=data.quantity, balance_after=new_balance, effective_date=time.today,
            goods_receipt_id=receipt.receipt_id, reference_type="purchase_order",
            reference_id=po_id, actor_type=ctx.actor_type, actor_employee_id=ctx.employee_id,
            reason="Goods receipt", record_source="application", occurred_at=time.now))
        db.flush()
        balance.on_hand_qty = new_balance
        balance.version += 1
        po.quantity_received = received + data.quantity
        po.quantity_received_basis = "goods_receipts"
        po.status = "Received" if po.quantity_received == po.quantity else "Partially Received"
        po.version += 1
        db.flush()
        audit.record(db, action="goods_receipt.posted", outcome="success",
                     actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                     entity_type="purchase_order", entity_id=po_id,
                     details={"receipt_id": receipt.receipt_id, "quantity": str(data.quantity),
                              "unit": po.unit, "status_to": po.status})
        audit.record(db, action="inventory.movement_recorded", outcome="success",
                     actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                     entity_type="inventory_balance", entity_id=balance.inventory_id,
                     details={"receipt_id": receipt.receipt_id, "po_id": po_id,
                              "quantity": str(data.quantity), "unit": po.unit,
                              "balance_after": str(new_balance)})
        requester = db.scalar(select(PurchaseRequest.requester_id)
                              .where(PurchaseRequest.pr_id == po.purchase_request_id))
        notify(db, [requester], kind="GOODS_RECEIVED",
               title=f"Goods received against {po_id}",
               body=f"{data.quantity.normalize():f} {po.unit} received; order is now {po.status}.",
               entity_type="purchase_order", entity_id=po_id, time=time)
        db.flush()
        for row in (po, balance):
            db.refresh(row)
        return ReceiptResult(
            receipt_id=receipt.receipt_id, po_id=po_id, po_status=po.status,
            quantity=data.quantity, unit=po.unit, quantity_received=po.quantity_received,
            outstanding_quantity=po.quantity - po.quantity_received,
            inventory_id=balance.inventory_id, balance_after=balance.on_hand_qty)

    return run_command(db, ctx, operation=f"goods_receipt.create:{po_id}", key=key, payload=data,
                       result_type=ReceiptResult, authorize=authorize, execute=execute,
                       time=time, ttl_hours=ttl_hours, entity_type="purchase_order",
                       entity_id=po_id)
