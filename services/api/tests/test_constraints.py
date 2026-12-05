"""PostgreSQL-enforced schema constraints. Each test runs inside an owner
transaction that is rolled back; savepoints isolate expected failures."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError


def _base(conn) -> None:  # minimal master data inside the rolled-back transaction
    conn.execute(text("""
        INSERT INTO departments (department_code, name, record_source) VALUES ('T_DEPT','T Dept','application');
        INSERT INTO employees (employee_id, full_name, department_code, app_role, email, status, record_source)
          VALUES ('T_E1','Test One','T_DEPT','EMPLOYEE','t1@test.example','Active','application');
        INSERT INTO vendors (vendor_id, name, status, record_source) VALUES ('T_V1','Vendor','Active','application');
        INSERT INTO customers (customer_id, name, status, record_source) VALUES ('T_C1','Cust','Active','application');
        INSERT INTO products (sku, product_name, status, record_source) VALUES ('T_SKU1','Prod','Active','application');
        INSERT INTO raw_materials (material_id, name, unit, preferred_vendor_id, unit_cost_aed, reorder_level, record_source)
          VALUES ('T_RM1','Mat','KG','T_V1',1.5,10,'application');
    """))


def _fails(conn, sql: str, params: dict | None = None, exc=IntegrityError) -> str:
    sp = conn.begin_nested()
    with pytest.raises(exc) as e:
        conn.execute(text(sql), params or {})
    sp.rollback()
    return str(e.value.orig.diag.constraint_name or e.value.orig.diag.message_primary)


def _ok(conn, sql: str, params: dict | None = None) -> None:
    conn.execute(text(sql), params or {})


INV = ("INSERT INTO inventory_balances (inventory_id, item_type, material_id, sku, warehouse, unit, "
       "on_hand_qty, record_source) VALUES (:id, :t, :m, :s, :w, 'KG', :q, 'application')")


def test_foreign_keys_enforced(owner_conn) -> None:
    _base(owner_conn)
    name = _fails(owner_conn, "INSERT INTO raw_materials (material_id, name, unit, preferred_vendor_id,"
                  " unit_cost_aed, reorder_level, record_source) VALUES ('T_RM9','x','KG','NOPE',1,1,"
                  "'application')")
    assert name == "fk_raw_materials_preferred_vendor_id_vendors"
    name = _fails(owner_conn, "INSERT INTO employees (employee_id, full_name, department_code, app_role,"
                  " email, status, record_source) VALUES ('T_E9','x','NO_DEPT','EMPLOYEE','x@x.x',"
                  "'Active','application')")
    assert name == "fk_employees_department_code_departments"


def test_primary_key_enforced(owner_conn) -> None:
    _base(owner_conn)
    assert _fails(owner_conn, "INSERT INTO vendors (vendor_id, name, status, record_source) "
                  "VALUES ('T_V1','dup','Active','application')") == "pk_vendors"


@pytest.mark.parametrize("sql,constraint", [
    ("UPDATE inventory_balances SET on_hand_qty = -1 WHERE inventory_id='T_I1'",
     "ck_inventory_balances_on_hand_nonneg"),
    ("UPDATE raw_materials SET unit_cost_aed = -0.01 WHERE material_id='T_RM1'",
     "ck_raw_materials_unit_cost_nonneg"),
    ("INSERT INTO purchase_requests (pr_id, request_date, requester_id, vendor_id, material_id, quantity,"
     " unit, total_value_aed, status, source_channel, record_source) VALUES ('T_PR0','2026-12-05','T_E1',"
     "'T_V1','T_RM1',0,'KG',0,'Approved','web','source_workbook')", "ck_purchase_requests_quantity_positive"),
    ("INSERT INTO sales_orders (so_id, order_date, customer_id, sku, quantity, unit, unit_price_aed,"
     " total_value_aed, status, record_source) VALUES ('T_SO0','2026-12-05','T_C1','T_SKU1',-5,'PCS',1,1,"
     "'On Hold','application')", "ck_sales_orders_quantity_positive"),
    ("INSERT INTO purchase_requests (pr_id, request_date, requester_id, vendor_id, material_id, quantity,"
     " unit, total_value_aed, status, source_channel, record_source) VALUES ('T_PR1','2026-12-05','T_E1',"
     "'T_V1','T_RM1',5,'KG',7.5,'Approved Maybe','web','source_workbook')", "ck_purchase_requests_status"),
    ("INSERT INTO purchase_requests (pr_id, request_date, requester_id, vendor_id, material_id, quantity,"
     " unit, total_value_aed, status, source_channel, record_source) VALUES ('T_PR2','2026-12-05','T_E1',"
     "'T_V1','T_RM1',5,'KG',7.5,'Approved','web','application')", "ck_purchase_requests_app_pr_complete"),
    ("UPDATE employees SET app_role = 'SUPERUSER' WHERE employee_id='T_E1'", "ck_employees_app_role"),
    ("UPDATE vendors SET record_source = 'made_up' WHERE vendor_id='T_V1'", "ck_vendors_record_source"),
])
def test_check_constraints(owner_conn, sql: str, constraint: str) -> None:
    _base(owner_conn)
    _ok(owner_conn, INV, {"id": "T_I1", "t": "RAW_MATERIAL", "m": "T_RM1", "s": None, "w": "W1", "q": 5})
    assert _fails(owner_conn, sql) == constraint


@pytest.mark.parametrize("item_type,material,sku", [
    ("RAW_MATERIAL", "T_RM1", "T_SKU1"),  # both set
    ("RAW_MATERIAL", None, None),         # neither set
    ("RAW_MATERIAL", None, "T_SKU1"),     # type/column mismatch
    ("FINISHED_GOOD", "T_RM1", None),     # type/column mismatch
])
def test_inventory_polymorphic_item_must_be_exactly_one(owner_conn, item_type, material, sku) -> None:
    _base(owner_conn)
    assert _fails(owner_conn, INV, {"id": "T_IX", "t": item_type, "m": material, "s": sku,
                                    "w": "W1", "q": 1}) == "ck_inventory_balances_exactly_one_item"


def test_duplicate_material_warehouse_rejected(owner_conn) -> None:
    _base(owner_conn)
    _ok(owner_conn, INV, {"id": "T_I1", "t": "RAW_MATERIAL", "m": "T_RM1", "s": None, "w": "W1", "q": 1})
    _ok(owner_conn, INV, {"id": "T_I2", "t": "RAW_MATERIAL", "m": "T_RM1", "s": None, "w": "W2", "q": 1})
    assert _fails(owner_conn, INV, {"id": "T_I3", "t": "RAW_MATERIAL", "m": "T_RM1", "s": None,
                                    "w": "W1", "q": 2}) == "uq_inventory_balances_material_warehouse"


def test_duplicate_product_warehouse_rejected(owner_conn) -> None:
    _base(owner_conn)
    _ok(owner_conn, INV, {"id": "T_I4", "t": "FINISHED_GOOD", "m": None, "s": "T_SKU1", "w": "FG", "q": 1})
    assert _fails(owner_conn, INV, {"id": "T_I5", "t": "FINISHED_GOOD", "m": None, "s": "T_SKU1",
                                    "w": "FG", "q": 2}) == "uq_inventory_balances_sku_warehouse"


PR = ("INSERT INTO purchase_requests (pr_id, request_date, submitted_at, requester_id, vendor_id, "
      "material_id, quantity, unit, unit_cost_aed, total_value_aed, status, source_channel, record_source)"
      " VALUES (:id, '2026-12-05', now(), 'T_E1', 'T_V1', 'T_RM1', :q, 'KG', 1.5, 7.5, :st, 'web',"
      " 'application')")


def test_open_duplicate_request_unique_index(owner_conn) -> None:
    _base(owner_conn)
    _ok(owner_conn, PR, {"id": "T_PR10", "q": 5, "st": "Pending Manager Approval"})
    assert _fails(owner_conn, PR, {"id": "T_PR11", "q": 5, "st": "Approval Blocked"}
                  ) == "uq_purchase_requests_open_duplicate"
    # A closed request with the same content does not block, nor does another quantity.
    _ok(owner_conn, PR, {"id": "T_PR12", "q": 5, "st": "Rejected"})
    _ok(owner_conn, PR, {"id": "T_PR13", "q": 6, "st": "Pending Manager Approval"})


def test_approval_step_sequence_unique(owner_conn) -> None:
    _base(owner_conn)
    _ok(owner_conn, PR, {"id": "T_PR20", "q": 5, "st": "Pending Manager Approval"})
    step = ("INSERT INTO approval_steps (pr_id, sequence, approval_level, status, record_source) "
            "VALUES ('T_PR20', 1, :lvl, 'Pending', 'application')")
    _ok(owner_conn, step, {"lvl": "DEPT_MANAGER"})
    assert _fails(owner_conn, step, {"lvl": "FINANCE_MANAGER"}) == "uq_approval_steps_pr_sequence"
    # A decision must name the approver.
    assert _fails(owner_conn, "UPDATE approval_steps SET status='Approved', decided_at=now() "
                  "WHERE pr_id='T_PR20'") == "ck_approval_steps_decision_has_approver"


PO = ("INSERT INTO purchase_orders (po_id, po_date, purchase_request_id, vendor_id, material_id, quantity,"
      " unit, total_value_aed, quantity_received, quantity_received_basis, status, record_source) VALUES "
      "(:id, '2026-12-05', :pr, 'T_V1', 'T_RM1', 5, 'KG', 7.5, 0, 'goods_receipts', 'Open', 'application')")


def test_application_po_requires_unique_purchase_request(owner_conn) -> None:
    _base(owner_conn)
    _ok(owner_conn, PR, {"id": "T_PR30", "q": 5, "st": "Approved"})
    assert _fails(owner_conn, PO, {"id": "T_PO0", "pr": None}) == "ck_purchase_orders_requires_pr"
    _ok(owner_conn, PO, {"id": "T_PO1", "pr": "T_PR30"})
    assert _fails(owner_conn, PO, {"id": "T_PO2", "pr": "T_PR30"}
                  ) == "uq_purchase_orders_purchase_request_id"
    assert _fails(owner_conn, "UPDATE purchase_orders SET quantity_received = 6 WHERE po_id='T_PO1'"
                  ) == "ck_purchase_orders_received_within_ordered"
    assert _fails(owner_conn, "UPDATE purchase_orders SET quantity_received = NULL WHERE po_id='T_PO1'"
                  ) == "ck_purchase_orders_received_basis_consistent"
    # Application POs cannot be 'Received' with an incomplete received quantity (migration 0002).
    assert _fails(owner_conn, "UPDATE purchase_orders SET status = 'Received', quantity_received = 4 "
                  "WHERE po_id='T_PO1'") == "ck_purchase_orders_received_status_consistent"
    _ok(owner_conn, "UPDATE purchase_orders SET status = 'Received', quantity_received = 5 "
        "WHERE po_id='T_PO1'")


def test_one_opening_balance_per_inventory_row(owner_conn) -> None:
    _base(owner_conn)
    _ok(owner_conn, INV, {"id": "T_I6", "t": "RAW_MATERIAL", "m": "T_RM1", "s": None, "w": "W1", "q": 5})
    mv = ("INSERT INTO inventory_movements (inventory_id, movement_type, quantity_delta, balance_after, "
          "effective_date, actor_type, record_source) VALUES ('T_I6', :t, 5, 5, '2026-12-02', 'system', "
          "'application')")
    _ok(owner_conn, mv, {"t": "OPENING_BALANCE"})
    assert _fails(owner_conn, mv, {"t": "OPENING_BALANCE"}) == "uq_inventory_movements_opening"
    # A goods-receipt movement must link to a receipt.
    assert _fails(owner_conn, mv, {"t": "GOODS_RECEIPT"}) == "ck_inventory_movements_receipt_link"


def test_financial_values_are_exact_decimals(owner_conn) -> None:
    _base(owner_conn)
    types = dict(owner_conn.execute(text(
        "SELECT table_name || '.' || column_name, data_type || '(' || numeric_precision || ',' || "
        "numeric_scale || ')' FROM information_schema.columns WHERE table_schema='public' AND "
        "(column_name LIKE '%aed%' OR column_name LIKE '%qty%' OR column_name LIKE 'quantity%' OR "
        "column_name IN ('reorder_level', 'planned_quantity', 'balance_after')) "
        "AND column_name <> 'quantity_received_basis'")).all())
    assert len(types) >= 20 and all(v is not None and v.startswith("numeric(14,") for v in types.values()), types
    assert not any("double" in v or "real" in v for v in types.values())
    # 0.1 + 0.2 is exactly 0.3 (no binary floating point anywhere in the path).
    _ok(owner_conn, "INSERT INTO customer_invoices (invoice_id, customer_id, issue_date, due_date, amount_aed,"
        " amount_paid_aed, status, record_source) VALUES ('T_INV1','T_C1','2026-12-01','2026-12-31', 0.1, 0, "
        "'Open','synthetic_supplement')")
    _ok(owner_conn, "UPDATE customer_invoices SET amount_aed = amount_aed + 0.2 WHERE invoice_id='T_INV1'")
    amount = owner_conn.execute(text("SELECT amount_aed FROM customer_invoices WHERE invoice_id='T_INV1'")
                                ).scalar()
    assert isinstance(amount, Decimal) and amount == Decimal("0.30")
    # Overflow beyond numeric(14,2) is rejected, not silently truncated.
    _fails(owner_conn, "UPDATE customer_invoices SET amount_aed = 1e13 WHERE invoice_id='T_INV1'",
           exc=DataError)


def test_invoices_cannot_be_labelled_source_workbook(owner_conn) -> None:
    _base(owner_conn)
    assert _fails(owner_conn, "INSERT INTO customer_invoices (invoice_id, customer_id, issue_date, due_date,"
                  " amount_aed, status, record_source) VALUES ('T_INV2','T_C1','2026-12-01','2026-12-31',"
                  " 10, 'Open', 'source_workbook')") == "ck_customer_invoices_record_source"
