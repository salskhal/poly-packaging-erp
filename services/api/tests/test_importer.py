"""Workbook importer: counts, preservation, FK resolution, ledger, idempotency,
synthetic separation and failure behaviour. Expectations are computed
independently from the workbook (raw openpyxl), not from the importer."""

from __future__ import annotations

import shutil
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from seed.importer import import_workbook
from seed.workbook import WorkbookValidationError, file_sha256, read_workbook
from tests.conftest import WORKBOOK, requires_workbook, seed_all, truncate_all

pytestmark = requires_workbook

ORIGINAL_SHA256 = "450ccd1ee206606bdae983abcf32eb8d3ef4c0b7b9d7cc1590ec1eb42aa7da0d"
EXPECTED = {"Customers": 5, "Vendors": 5, "Products": 5, "Raw_Materials": 6, "Inventory": 10,
            "Employees": 6, "Purchase_Requests": 4, "Purchase_Orders": 3, "Sales_Orders": 4,
            "Production_Orders": 3, "Approval_Log": 5}
TABLE_FOR = {"Customers": "customers", "Vendors": "vendors", "Products": "products",
             "Raw_Materials": "raw_materials", "Inventory": "inventory_balances",
             "Employees": "employees", "Purchase_Requests": "purchase_requests",
             "Purchase_Orders": "purchase_orders", "Sales_Orders": "sales_orders",
             "Production_Orders": "production_orders", "Approval_Log": "approval_steps"}


def raw_rows(sheet: str) -> list[dict]:
    """Independent reading of the workbook (no importer code involved)."""
    wb = openpyxl.load_workbook(WORKBOOK, read_only=True, data_only=True)
    rows = list(wb[sheet].iter_rows(values_only=True))
    wb.close()
    header = rows[0]
    return [dict(zip(header, r, strict=False)) for r in rows[1:] if any(v is not None for v in r)]


def q(engine, sql: str, **p):  # type: ignore[no-untyped-def]
    with engine.connect() as c:
        return c.execute(text(sql), p).all()


def test_original_workbook_unchanged() -> None:
    assert file_sha256(WORKBOOK) == ORIGINAL_SHA256


@pytest.mark.parametrize("sheet,expected", EXPECTED.items())
def test_source_counts_match_workbook_and_database(seeded, owner_engine, sheet, expected) -> None:
    assert len(raw_rows(sheet)) == expected  # independent workbook count
    n = q(owner_engine, f"SELECT count(*) FROM {TABLE_FOR[sheet]} WHERE record_source='source_workbook'")[0][0]
    assert n == expected


def test_derived_rows_are_distinguished_from_source_rows(seeded, owner_engine) -> None:
    counts = dict(q(owner_engine, "SELECT record_source, count(*) FROM inventory_movements GROUP BY 1"))
    assert counts == {"derived_from_source": 10}
    assert q(owner_engine, "SELECT count(*) FROM departments WHERE record_source='derived_from_source'"
             )[0][0] == 5
    assert dict(q(owner_engine, "SELECT approval_level, threshold_exclusive_aed FROM approval_policies "
                  "WHERE record_source='derived_from_source'")) == {
        "DEPT_MANAGER": Decimal("0.00"), "FINANCE_MANAGER": Decimal("25000.00"),
        "SENIOR_APPROVER": Decimal("100000.00")}


def test_original_identifiers_and_values_preserved(seeded, owner_engine) -> None:
    for r in raw_rows("Raw_Materials"):
        row = q(owner_engine, "SELECT name, unit, preferred_vendor_id, unit_cost_aed, reorder_level "
                "FROM raw_materials WHERE material_id=:i", i=r["Material_ID"])[0]
        assert row.name == r["Material_Name"] and row.unit == r["Unit"]
        assert row.preferred_vendor_id == r["Preferred_Vendor_ID"]
        assert row.unit_cost_aed == Decimal(repr(r["Unit_Cost_AED"]))
        assert row.reorder_level == Decimal(r["Reorder_Level"])
    for r in raw_rows("Purchase_Requests"):
        row = q(owner_engine, "SELECT * FROM purchase_requests WHERE pr_id=:i", i=r["PR_ID"])[0]
        assert (row.requester_id, row.vendor_id, row.material_id, row.status, row.priority,
                row.notes, row.source_approver_id) == (
            r["Requester_ID"], r["Vendor_ID"], r["Material_ID"], r["Status"], r["Priority"],
            r["Notes"], r["Approver_ID"])
        assert row.total_value_aed == Decimal(r["Total_Value_AED"])
        assert row.request_date.isoformat() == r["Request_Date"]
    for r in raw_rows("Employees"):
        row = q(owner_engine, "SELECT source_role, app_role, status FROM employees WHERE employee_id=:i",
                i=r["Employee_ID"])[0]
        assert row.source_role == r["Role"] and row.status == r["Status"]
    for r in raw_rows("Sales_Orders"):
        row = q(owner_engine, "SELECT status, unit_price_aed, requested_delivery FROM sales_orders "
                "WHERE so_id=:i", i=r["SO_ID"])[0]
        assert row.status == r["Status"]
        assert row.unit_price_aed == Decimal(repr(r["Unit_Price_AED"]))
        assert row.requested_delivery.isoformat() == r["Requested_Delivery"]


def test_role_mapping(seeded, owner_engine) -> None:
    roles = dict(q(owner_engine, "SELECT employee_id, app_role FROM employees"))
    assert roles == {"EMP001": "EMPLOYEE", "EMP002": "EMPLOYEE", "EMP003": "MANAGER",
                     "EMP004": "FINANCE", "EMP005": "ADMIN", "EMP006": "EMPLOYEE"}


def test_foreign_keys_resolved_from_workbook(seeded, owner_engine) -> None:
    customers = {r["Customer_Name"]: r["Customer_ID"] for r in raw_rows("Customers")}
    for p in raw_rows("Products"):
        row = q(owner_engine, "SELECT primary_customer_id, source_primary_customer_name FROM products "
                "WHERE sku=:s", s=p["SKU"])[0]
        assert row.primary_customer_id == customers[p["Primary_Customer"]]
        assert row.source_primary_customer_name == p["Primary_Customer"]
    for inv in raw_rows("Inventory"):
        row = q(owner_engine, "SELECT item_type, material_id, sku, warehouse_reorder_level, target_stock_qty"
                " FROM inventory_balances WHERE inventory_id=:i", i=inv["Inventory_ID"])[0]
        if inv["Item_Type"] == "Raw Material":
            assert (row.item_type, row.material_id, row.sku) == ("RAW_MATERIAL", inv["Item_ID"], None)
        else:
            assert (row.item_type, row.material_id, row.sku) == ("FINISHED_GOOD", None, inv["Item_ID"])
        assert row.warehouse_reorder_level == Decimal(inv["Reorder_Level"])
        assert row.target_stock_qty == Decimal(inv["Target_Stock_Qty"])
    steps = q(owner_engine, "SELECT source_approval_id, pr_id, sequence, approval_level, status, "
              "source_decision_date FROM approval_steps ORDER BY source_approval_id")
    assert [(s.source_approval_id, s.pr_id, s.sequence, s.approval_level, s.status) for s in steps] == [
        ("APR-001", "PR-2026-001", 1, "DEPT_MANAGER", "Pending"),
        ("APR-002", "PR-2026-002", 1, "DEPT_MANAGER", "Pending"),
        ("APR-003", "PR-2026-003", 1, "DEPT_MANAGER", "Rejected"),
        ("APR-004", "PR-2026-004", 1, "DEPT_MANAGER", "Approved"),
        ("APR-005", "PR-2026-004", 2, "FINANCE_MANAGER", "Pending")]


def test_opening_balance_ledger_reconciles(seeded, owner_engine) -> None:
    rows = q(owner_engine, """
        SELECT b.inventory_id, b.on_hand_qty, coalesce(sum(m.quantity_delta), 0) AS ledger,
               count(*) FILTER (WHERE m.movement_type = 'OPENING_BALANCE') AS openings,
               min(m.effective_date) AS eff, b.source_last_updated
        FROM inventory_balances b LEFT JOIN inventory_movements m USING (inventory_id)
        GROUP BY b.inventory_id, b.on_hand_qty, b.source_last_updated""")
    assert len(rows) == 10
    expected = {r["Inventory_ID"]: Decimal(r["On_Hand_Qty"]) for r in raw_rows("Inventory")}
    for r in rows:
        assert r.on_hand_qty == r.ledger == expected[r.inventory_id]
        assert r.openings == 1 and r.eff == r.source_last_updated
    # Historical goods receipts are not replayed (no double counting).
    assert q(owner_engine, "SELECT count(*) FROM goods_receipts")[0][0] == 0
    assert q(owner_engine, "SELECT count(*) FROM inventory_movements WHERE movement_type <> "
             "'OPENING_BALANCE'")[0][0] == 0


def test_unknown_legacy_received_quantity_is_not_invented(seeded, owner_engine) -> None:
    rows = {r.po_id: r for r in q(owner_engine, "SELECT po_id, status, quantity, quantity_received, "
                                  "quantity_received_basis FROM purchase_orders")}
    assert rows["PO-2026-101"].status == "Partially Received"
    assert rows["PO-2026-101"].quantity_received is None
    assert rows["PO-2026-101"].quantity_received_basis == "not_recorded_in_source"
    assert rows["PO-2026-102"].quantity_received == 0
    assert rows["PO-2026-103"].quantity_received == rows["PO-2026-103"].quantity


def test_historical_inactive_vendor_request_preserved(seeded, owner_engine) -> None:
    row = q(owner_engine, "SELECT p.status, v.status AS vendor_status FROM purchase_requests p "
            "JOIN vendors v USING (vendor_id) WHERE pr_id='PR-2026-003'")[0]
    assert (row.status, row.vendor_status) == ("Rejected", "Inactive")


def test_material_level_reorder_data_supports_decision_d1(seeded, owner_engine) -> None:
    """Data-level check only (the BR05 service is M2): computed, not hardcoded in code."""
    below = {r[0] for r in q(owner_engine, """
        SELECT m.material_id FROM raw_materials m JOIN inventory_balances b USING (material_id)
        GROUP BY m.material_id, m.reorder_level HAVING sum(b.on_hand_qty) < m.reorder_level""")}
    assert below == {"RM001", "RM002", "RM003", "RM004", "RM006"}


def test_synthetic_records_are_separated_and_labelled(seeded, owner_engine) -> None:
    assert q(owner_engine, "SELECT DISTINCT record_source FROM customer_invoices") == [("synthetic_supplement",)]
    assert q(owner_engine, "SELECT DISTINCT record_source FROM user_accounts") == [("synthetic_supplement",)]
    assert q(owner_engine, "SELECT DISTINCT record_source FROM documents") == [("synthetic_supplement",)]
    for table in ("customers", "vendors", "products", "raw_materials", "employees", "purchase_requests",
                  "purchase_orders", "sales_orders", "production_orders", "inventory_balances"):
        assert q(owner_engine, f"SELECT DISTINCT record_source FROM {table}") == [("source_workbook",)], table
    # Synthetic data must not alter acceptance scenarios: no extra PRs/POs/SOs, no
    # invented senior approver, only source employees.
    assert q(owner_engine, "SELECT count(*) FROM purchase_requests")[0][0] == 4
    assert q(owner_engine, "SELECT count(*) FROM employees")[0][0] == 6
    assert q(owner_engine, "SELECT count(*) FROM employees WHERE app_role='SENIOR_APPROVER'")[0][0] == 0
    routing = dict(q(owner_engine, "SELECT department_code, approver_employee_id FROM department_approvers"))
    assert routing == {d: "EMP003" for d in ("PROCUREMENT", "PRODUCTION", "SALES", "IT", "FINANCE")}
    assert q(owner_engine, "SELECT record_source FROM department_approvers WHERE department_code="
             "'PROCUREMENT'") == [("derived_from_source",)]


def test_document_full_text_search_works(seeded, owner_engine) -> None:
    hits = q(owner_engine, "SELECT d.doc_id FROM document_chunks c JOIN documents d USING (doc_id) "
             "WHERE c.tsv @@ websearch_to_tsquery('english', 'inactive vendor') GROUP BY d.doc_id")
    assert ("POL-PROC-001",) in hits


def test_rerun_is_idempotent(seeded, owner_engine) -> None:
    before = q(owner_engine, "SELECT relname, n_live_tup FROM pg_stat_user_tables ORDER BY 1")
    tables = [r[0] for r in before if r[0] not in ("audit_events",)]
    counts_before = {t: q(owner_engine, f'SELECT count(*) FROM "{t}"')[0][0] for t in tables}
    rep, syn = seed_all(owner_engine)
    assert dict(rep.inserted) == {} and dict(syn.inserted) == {}
    assert not any(rep.preserved.values()) and not any(syn.preserved.values())
    counts_after = {t: q(owner_engine, f'SELECT count(*) FROM "{t}"')[0][0] for t in tables}
    assert counts_after == counts_before


def test_rerun_preserves_application_changes(seeded, owner_engine) -> None:
    with owner_engine.begin() as c:
        c.execute(text("UPDATE purchase_requests SET status='Approved' WHERE pr_id='PR-2026-001'"))
        c.execute(text("UPDATE inventory_balances SET on_hand_qty = on_hand_qty WHERE inventory_id='INV001'"))
    try:
        rep, _ = seed_all(owner_engine)
        assert q(owner_engine, "SELECT status FROM purchase_requests WHERE pr_id='PR-2026-001'"
                 ) == [("Approved",)]
        assert any(p.startswith("PR-2026-001: status") for p in rep.preserved["purchase_requests"])
        assert dict(rep.inserted) == {}
    finally:
        with owner_engine.begin() as c:
            c.execute(text("UPDATE purchase_requests SET status='Pending Manager Approval' "
                           "WHERE pr_id='PR-2026-001'"))


def _corrupt_copy(tmp_path: Path, mutate) -> Path:  # type: ignore[no-untyped-def]
    dst = tmp_path / "corrupt.xlsx"
    shutil.copyfile(WORKBOOK, dst)
    wb = openpyxl.load_workbook(dst)
    mutate(wb)
    wb.save(dst)
    return dst


@pytest.mark.parametrize("label,mutate,expected", [
    ("unknown FK", lambda wb: wb["Purchase_Requests"].cell(2, 4, "VEND999"), "not found in Vendors"),
    ("negative qty", lambda wb: wb["Purchase_Orders"].cell(2, 5, -5), "must be positive"),
    ("bad status", lambda wb: wb["Vendors"].cell(2, 6, "Sort of active"), "unexpected Status"),
    ("bad date", lambda wb: wb["Sales_Orders"].cell(2, 2, "31/12/2026"), "invalid Order_Date"),
    ("ambiguous customer", lambda wb: wb["Customers"].cell(3, 2, "Gulf Foods Manufacturing"), "ambiguous"),
    ("renamed column", lambda wb: wb["Inventory"].cell(1, 6, "OnHand"), "unexpected header"),
    ("duplicate id", lambda wb: wb["Vendors"].cell(3, 1, "VEND001"), "duplicate Vendor_ID"),
    ("missing required", lambda wb: setattr(wb["Employees"].cell(2, 3), "value", None),
     "required value Department"),
    ("so arithmetic", lambda wb: wb["Sales_Orders"].cell(2, 8, 9999), "Total_Value_AED"),
    ("item name mismatch", lambda wb: wb["Inventory"].cell(2, 3, "Wrong Resin"), "does not match"),
])
def test_invalid_source_data_rejected(tmp_path, label, mutate, expected) -> None:
    path = _corrupt_copy(tmp_path, mutate)
    with pytest.raises(WorkbookValidationError) as exc:
        read_workbook(path)
    assert any(expected in e for e in exc.value.errors), (label, exc.value.errors)
    assert file_sha256(WORKBOOK) == ORIGINAL_SHA256  # original untouched


def test_missing_workbook_has_clear_message(tmp_path) -> None:
    with pytest.raises(FileNotFoundError, match="requirements/ folder"):
        read_workbook(tmp_path / "nope.xlsx")


def test_failed_import_writes_nothing(seeded, owner_engine) -> None:
    """A database-level failure part-way through rolls the whole import back."""
    truncate_all(owner_engine)
    wb = read_workbook(WORKBOOK)
    wb.sheets["Sales_Orders"][0]["Customer_ID"] = "CUST999"  # passes reader, fails FK in DB
    try:
        with pytest.raises(Exception), Session(owner_engine) as s, s.begin():  # noqa: B017
            import_workbook(s, wb)
        assert q(owner_engine, "SELECT count(*) FROM customers")[0][0] == 0
        assert q(owner_engine, "SELECT count(*) FROM audit_events")[0][0] == 0
    finally:
        truncate_all(owner_engine)
        seed_all(owner_engine)
