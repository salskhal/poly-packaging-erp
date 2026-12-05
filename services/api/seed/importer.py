"""Idempotent, transactional import of the original workbook into PostgreSQL.

Rules:
  * master data before dependent transactions; original identifiers kept;
  * one transaction for the whole import (all-or-nothing), serialised with an
    advisory lock so two runs cannot interleave;
  * insert-if-missing by natural key. An existing row is NEVER modified: if it
    differs from the source (e.g. a request approved in the application) it is
    reported as "preserved" so legitimate application changes survive reruns;
  * inventory on-hand quantities become OPENING_BALANCE ledger movements dated
    on the snapshot date; historical goods receipts are NOT replayed;
  * future-transaction validations (e.g. BR04 active vendor) are not applied
    to history: PR-2026-003 for an inactive vendor is imported unchanged.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import (
    ApprovalPolicy,
    ApprovalStep,
    AuditEvent,
    Customer,
    Department,
    Employee,
    InventoryBalance,
    InventoryMovement,
    Product,
    ProductionOrder,
    PurchaseOrder,
    PurchaseRequest,
    RawMaterial,
    SalesOrder,
    Vendor,
)
from seed.workbook import Workbook

SRC = "source_workbook"
DERIVED = "derived_from_source"
IMPORT_LOCK_KEY = 0x504F4C59  # "POLY": serialises importer / seed runs

ROLE_MAP = {"Employee": "EMPLOYEE", "Department Manager": "MANAGER",
            "Finance Manager": "FINANCE", "Administrator": "ADMIN"}
ITEM_TYPE_MAP = {"Raw Material": "RAW_MATERIAL", "Finished Good": "FINISHED_GOOD"}
APPROVAL_LEVEL_MAP = {"Manager": ("DEPT_MANAGER", 1), "Finance": ("FINANCE_MANAGER", 2)}
DECISION_MAP = {"Pending": "Pending", "Approved": "Approved", "Rejected": "Rejected"}
# Stage order and references. The AED thresholds themselves are parsed from the
# workbook's BR01-BR03 Condition text (seed.workbook.parse_approval_thresholds);
# a stage is required when the total is strictly greater than its threshold.
APPROVAL_STAGES = [
    ("DEPT_MANAGER", 1, "BR01/BR02/BR03: department manager approval"),
    ("FINANCE_MANAGER", 2, "BR02/BR03: finance manager approval above the BR01 limit"),
    ("SENIOR_APPROVER", 3, "BR03: senior approver above the BR02 limit"),
]


def department_code(name: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in name.strip().upper())


@dataclass
class ImportReport:
    workbook_sha256: str = ""
    source_counts: dict[str, int] = field(default_factory=dict)
    inserted: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    unchanged: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    preserved: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "workbook_sha256": self.workbook_sha256,
            "source_counts": dict(self.source_counts),
            "inserted": dict(self.inserted),
            "unchanged": dict(self.unchanged),
            "preserved_differs_from_source": {k: v for k, v in self.preserved.items() if v},
            "warnings": list(self.warnings),
        }


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        return a is not None and b is not None and Decimal(a) == Decimal(b)
    return a == b


def upsert(session: Session, model: type, key: dict[str, Any], values: dict[str, Any],
           report: ImportReport) -> tuple[Any, bool]:
    """Insert if missing; otherwise leave untouched and report any differences.
    Returns (row, inserted)."""
    table = model.__tablename__
    pk = tuple(key.values())
    obj = session.get(model, pk[0] if len(pk) == 1 else pk)
    if obj is None:
        obj = model(**key, **values)
        session.add(obj)
        report.inserted[table] += 1
        return obj, True
    diffs = sorted(k for k, v in values.items() if not _same(getattr(obj, k), v))
    if diffs:
        report.preserved[table].append(f"{'/'.join(map(str, pk))}: {', '.join(diffs)}")
    else:
        report.unchanged[table] += 1
    return obj, False


def import_workbook(session: Session, wb: Workbook) -> ImportReport:
    """Runs inside the caller's transaction; the caller commits or rolls back."""
    report = ImportReport(workbook_sha256=wb.sha256, source_counts=wb.counts())
    report.warnings.extend(wb.warnings)
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": IMPORT_LOCK_KEY})
    S = wb.sheets

    # --- Departments (derived from Employees.Department) ---
    for name in sorted({e["Department"] for e in S["Employees"]}):
        upsert(session, Department, {"department_code": department_code(name)},
               {"name": name, "record_source": DERIVED}, report)
    session.flush()

    for c in S["Customers"]:
        upsert(session, Customer, {"customer_id": c["Customer_ID"]}, {
            "name": c["Customer_Name"], "country": c["Country"], "contact_name": c["Contact_Name"],
            "email": c["Email"], "payment_terms": c["Payment_Terms"], "status": c["Status"],
            "record_source": SRC}, report)
    for v in S["Vendors"]:
        upsert(session, Vendor, {"vendor_id": v["Vendor_ID"]}, {
            "name": v["Vendor_Name"], "country": v["Country"], "category": v["Category"],
            "lead_time_days": v["Lead_Time_Days"], "status": v["Status"], "email": v["Email"],
            "record_source": SRC}, report)
    for e in S["Employees"]:
        upsert(session, Employee, {"employee_id": e["Employee_ID"]}, {
            "full_name": e["Employee_Name"], "department_code": department_code(e["Department"]),
            "source_role": e["Role"], "app_role": ROLE_MAP[e["Role"]],
            "email": e["Email"].lower(), "status": e["Status"], "record_source": SRC}, report)
    session.flush()

    customer_by_name = {c["Customer_Name"]: c["Customer_ID"] for c in S["Customers"]}
    for p in S["Products"]:
        upsert(session, Product, {"sku": p["SKU"]}, {
            "product_name": p["Product_Name"], "product_category": p["Product_Category"],
            "primary_customer_id": customer_by_name[p["Primary_Customer"]],
            "source_primary_customer_name": p["Primary_Customer"],
            "packaging_type": p["Packaging_Type"], "pack_size": p["Pack_Size"],
            "status": p["Status"], "record_source": SRC}, report)
    for m in S["Raw_Materials"]:
        upsert(session, RawMaterial, {"material_id": m["Material_ID"]}, {
            "name": m["Material_Name"], "category": m["Category"], "unit": m["Unit"],
            "preferred_vendor_id": m["Preferred_Vendor_ID"], "unit_cost_aed": m["Unit_Cost_AED"],
            "reorder_level": m["Reorder_Level"], "record_source": SRC}, report)
    for level, seq, ref in APPROVAL_STAGES:
        threshold = wb.approval_thresholds[level]
        existing = session.scalar(select(ApprovalPolicy).where(
            ApprovalPolicy.approval_level == level))
        if existing is None:
            session.add(ApprovalPolicy(approval_level=level, sequence=seq,
                                       threshold_exclusive_aed=threshold, rule_reference=ref,
                                       record_source=DERIVED))
            report.inserted["approval_policies"] += 1
        elif (existing.sequence, Decimal(existing.threshold_exclusive_aed)) != (seq, threshold):
            report.preserved["approval_policies"].append(f"{level}: sequence/threshold")
        else:
            report.unchanged["approval_policies"] += 1
    session.flush()

    # --- Inventory snapshot + opening-balance ledger ---
    for inv in S["Inventory"]:
        is_rm = inv["Item_Type"] == "Raw Material"
        bal, inserted = upsert(session, InventoryBalance, {"inventory_id": inv["Inventory_ID"]}, {
            "item_type": ITEM_TYPE_MAP[inv["Item_Type"]],
            "material_id": inv["Item_ID"] if is_rm else None,
            "sku": None if is_rm else inv["Item_ID"],
            "source_item_type": inv["Item_Type"], "source_item_name": inv["Item_Name"],
            "warehouse": inv["Warehouse"], "unit": inv["Unit"],
            "on_hand_qty": inv["On_Hand_Qty"], "target_stock_qty": inv["Target_Stock_Qty"],
            "warehouse_reorder_level": inv["Reorder_Level"],
            "source_last_updated": inv["Last_Updated"], "record_source": SRC}, report)
        if inserted:
            session.flush()
            session.add(InventoryMovement(
                inventory_id=inv["Inventory_ID"], movement_type="OPENING_BALANCE",
                quantity_delta=inv["On_Hand_Qty"], balance_after=inv["On_Hand_Qty"],
                effective_date=inv["Last_Updated"], reference_type="workbook_snapshot",
                reference_id=inv["Inventory_ID"], actor_type="system",
                reason="Opening balance from workbook Inventory snapshot", record_source=DERIVED))
            report.inserted["inventory_movements"] += 1
        else:
            has_opening = session.scalar(select(InventoryMovement.movement_id).where(
                InventoryMovement.inventory_id == inv["Inventory_ID"],
                InventoryMovement.movement_type == "OPENING_BALANCE"))
            if has_opening is None:
                raise RuntimeError(f"inventory {inv['Inventory_ID']} exists without an opening "
                                   "balance movement: ledger integrity problem")
            report.unchanged["inventory_movements"] += 1
    session.flush()

    # --- Transactions (history imported as-is) ---
    for r in S["Purchase_Requests"]:
        upsert(session, PurchaseRequest, {"pr_id": r["PR_ID"]}, {
            "request_date": r["Request_Date"], "submitted_at": None,
            "requester_id": r["Requester_ID"], "vendor_id": r["Vendor_ID"],
            "material_id": r["Material_ID"], "quantity": r["Quantity"], "unit": r["Unit"],
            "unit_cost_aed": None, "total_value_aed": r["Total_Value_AED"],
            "status": r["Status"], "source_approver_id": r["Approver_ID"],
            "priority": r["Priority"], "notes": r["Notes"], "source_channel": "source_import",
            "record_source": SRC}, report)
    session.flush()

    for a in S["Approval_Log"]:
        level, seq = APPROVAL_LEVEL_MAP[a["Approval_Level"]]
        existing = session.scalar(select(ApprovalStep).where(
            ApprovalStep.source_approval_id == a["Approval_ID"]))
        values = {"pr_id": a["Reference_ID"], "sequence": seq, "approval_level": level,
                  "approver_id": a["Approver_ID"], "status": DECISION_MAP[a["Decision"]],
                  "comment": a["Comments"], "source_level": a["Approval_Level"],
                  "source_decision": a["Decision"], "source_decision_date": a["Decision_Date"],
                  "record_source": SRC}
        if existing is None:
            session.add(ApprovalStep(source_approval_id=a["Approval_ID"], **values))
            report.inserted["approval_steps"] += 1
        else:
            diffs = sorted(k for k, v in values.items() if not _same(getattr(existing, k), v))
            if diffs:
                report.preserved["approval_steps"].append(f"{a['Approval_ID']}: {', '.join(diffs)}")
            else:
                report.unchanged["approval_steps"] += 1
    session.flush()

    for po in S["Purchase_Orders"]:
        status = po["Status"]
        if status == "Partially Received":
            received, basis = None, "not_recorded_in_source"  # PO-2026-101: unknown, not invented
        elif status == "Received":
            received, basis = po["Quantity"], "derived_from_status"
        else:  # Open / Cancelled
            received, basis = Decimal("0"), "derived_from_status"
        upsert(session, PurchaseOrder, {"po_id": po["PO_ID"]}, {
            "po_date": po["PO_Date"], "purchase_request_id": None, "vendor_id": po["Vendor_ID"],
            "material_id": po["Material_ID"], "quantity": po["Quantity"], "unit": po["Unit"],
            "unit_cost_aed": None, "total_value_aed": po["Total_Value_AED"],
            "quantity_received": received, "quantity_received_basis": basis, "status": status,
            "expected_delivery": po["Expected_Delivery"], "created_by": po["Created_By"],
            "record_source": SRC}, report)
    for so in S["Sales_Orders"]:
        upsert(session, SalesOrder, {"so_id": so["SO_ID"]}, {
            "order_date": so["Order_Date"], "customer_id": so["Customer_ID"], "sku": so["SKU"],
            "quantity": so["Quantity"], "unit": so["Unit"],
            "unit_price_aed": so["Unit_Price_AED"], "total_value_aed": so["Total_Value_AED"],
            "status": so["Status"], "requested_delivery": so["Requested_Delivery"],
            "record_source": SRC}, report)
    session.flush()
    for mo in S["Production_Orders"]:
        upsert(session, ProductionOrder, {"mo_id": mo["MO_ID"]}, {
            "created_date": mo["Created_Date"], "sku": mo["SKU"],
            "planned_quantity": mo["Planned_Quantity"], "unit": mo["Unit"],
            "status": mo["Status"], "target_completion": mo["Target_Completion"],
            "sales_order_id": mo["Sales_Order_ID"], "record_source": SRC}, report)
    session.flush()

    # Continue the PR / PO number sequences after the imported identifiers.
    _advance_sequence(session, "purchase_request_number_seq",
                      [r["PR_ID"] for r in S["Purchase_Requests"]])
    _advance_sequence(session, "purchase_order_number_seq",
                      [r["PO_ID"] for r in S["Purchase_Orders"]])

    session.add(AuditEvent(actor_type="system", action="data.workbook_import",
                           entity_type="workbook", entity_id=wb.sha256[:16], outcome="success",
                           details={"sha256": wb.sha256, "inserted": dict(report.inserted),
                                    "preserved": {k: len(v) for k, v in report.preserved.items()}}))
    session.flush()
    return report


def _advance_sequence(session: Session, seq: str, ids: list[str]) -> None:
    numbers = [int(i.rsplit("-", 1)[-1]) for i in ids if i.rsplit("-", 1)[-1].isdigit()]
    if not numbers:
        return
    session.execute(text(
        f"SELECT setval('{seq}', GREATEST(:n, (SELECT CASE WHEN is_called THEN last_value "
        f"ELSE 0 END FROM {seq})), true)"), {"n": max(numbers)})

