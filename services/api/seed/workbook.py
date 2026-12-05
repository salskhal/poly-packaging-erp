"""Read-only, validating reader for the original assessment workbook.

Pure functions: no database access. Every problem is collected and raised
together as WorkbookValidationError so corrupt or unexpected input fails
loudly instead of being imported partially or "fixed" silently.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl

# Exact headers expected per sheet (order-sensitive): unexpected structure = corruption.
SHEETS: dict[str, list[str]] = {
    "Customers": ["Customer_ID", "Customer_Name", "Country", "Contact_Name", "Email",
                  "Payment_Terms", "Status"],
    "Vendors": ["Vendor_ID", "Vendor_Name", "Country", "Category", "Lead_Time_Days", "Status",
                "Email"],
    "Products": ["SKU", "Product_Name", "Product_Category", "Primary_Customer", "Packaging_Type",
                 "Pack_Size", "Status"],
    "Raw_Materials": ["Material_ID", "Material_Name", "Category", "Unit", "Preferred_Vendor_ID",
                      "Unit_Cost_AED", "Reorder_Level"],
    "Inventory": ["Inventory_ID", "Item_ID", "Item_Name", "Item_Type", "Unit", "On_Hand_Qty",
                  "Target_Stock_Qty", "Reorder_Level", "Warehouse", "Last_Updated"],
    "Employees": ["Employee_ID", "Employee_Name", "Department", "Role", "Email", "Status"],
    "Purchase_Requests": ["PR_ID", "Request_Date", "Requester_ID", "Vendor_ID", "Material_ID",
                          "Quantity", "Unit", "Total_Value_AED", "Status", "Approver_ID",
                          "Priority", "Notes"],
    "Purchase_Orders": ["PO_ID", "PO_Date", "Vendor_ID", "Material_ID", "Quantity", "Unit",
                        "Total_Value_AED", "Status", "Expected_Delivery", "Created_By"],
    "Sales_Orders": ["SO_ID", "Order_Date", "Customer_ID", "SKU", "Quantity", "Unit",
                     "Unit_Price_AED", "Total_Value_AED", "Status", "Requested_Delivery"],
    "Production_Orders": ["MO_ID", "Created_Date", "SKU", "Planned_Quantity", "Unit", "Status",
                          "Target_Completion", "Sales_Order_ID"],
    "Approval_Log": ["Approval_ID", "Reference_ID", "Approver_ID", "Approval_Level", "Decision",
                     "Decision_Date", "Comments"],
    "Business_Rules": ["Rule_ID", "Rule_Name", "Condition", "Expected_Behaviour"],
}
OPTIONAL_COLUMNS = {("Approval_Log", "Comments")}

# Values the workbook is allowed to contain (source vocabulary, verbatim).
ALLOWED = {
    ("Customers", "Status"): {"Active", "On Hold"},
    ("Vendors", "Status"): {"Active", "Inactive"},
    ("Products", "Status"): {"Active", "On Hold"},
    ("Inventory", "Item_Type"): {"Raw Material", "Finished Good"},
    ("Employees", "Status"): {"Active", "Inactive"},
    ("Employees", "Role"): {"Employee", "Department Manager", "Finance Manager", "Administrator"},
    ("Purchase_Requests", "Status"): {"Pending Manager Approval", "Pending Finance Approval",
                                      "Approved", "Rejected", "Cancelled"},
    ("Purchase_Requests", "Priority"): {"Low", "Normal", "High", "Urgent"},
    ("Purchase_Orders", "Status"): {"Open", "Partially Received", "Received", "Cancelled"},
    ("Sales_Orders", "Status"): {"In Production", "Pending Inventory", "Ready to Dispatch",
                                 "On Hold", "Dispatched", "Cancelled"},
    ("Production_Orders", "Status"): {"Planned", "In Progress", "Completed", "On Hold",
                                      "Cancelled"},
    ("Approval_Log", "Approval_Level"): {"Manager", "Finance"},
    ("Approval_Log", "Decision"): {"Pending", "Approved", "Rejected"},
}

PRIMARY_KEYS = {
    "Customers": "Customer_ID", "Vendors": "Vendor_ID", "Products": "SKU",
    "Raw_Materials": "Material_ID", "Inventory": "Inventory_ID", "Employees": "Employee_ID",
    "Purchase_Requests": "PR_ID", "Purchase_Orders": "PO_ID", "Sales_Orders": "SO_ID",
    "Production_Orders": "MO_ID", "Approval_Log": "Approval_ID", "Business_Rules": "Rule_ID",
}

DATE_COLUMNS = {"Last_Updated", "Request_Date", "PO_Date", "Expected_Delivery", "Order_Date",
                "Requested_Delivery", "Created_Date", "Target_Completion", "Decision_Date"}
# column -> max decimal places allowed (matches the DB column scale)
DECIMAL_COLUMNS = {"Unit_Cost_AED": 4, "Unit_Price_AED": 4, "Reorder_Level": 3,
                   "On_Hand_Qty": 3, "Target_Stock_Qty": 3, "Quantity": 3,
                   "Planned_Quantity": 3, "Total_Value_AED": 2}
INT_COLUMNS = {"Lead_Time_Days"}


class WorkbookValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("Workbook validation failed:\n  - " + "\n  - ".join(errors))


@dataclass
class Workbook:
    path: Path
    sha256: str
    sheets: dict[str, list[dict[str, Any]]]
    warnings: list[str] = field(default_factory=list)
    approval_thresholds: dict[str, Decimal] = field(default_factory=dict)

    def counts(self) -> dict[str, int]:
        return {name: len(rows) for name, rows in self.sheets.items()}

    def by_id(self, sheet: str) -> dict[str, dict[str, Any]]:
        key = PRIMARY_KEYS[sheet]
        return {r[key]: r for r in self.sheets[sheet]}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _to_decimal(value: Any, places: int) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    if isinstance(value, float):
        d = Decimal(repr(value))  # shortest round-trip repr: 7.8 -> Decimal('7.8')
    elif isinstance(value, (int, Decimal)):
        d = Decimal(value)
    elif isinstance(value, str):
        d = Decimal(value.strip())
    else:
        raise ValueError(f"unsupported numeric value {value!r}")
    if not d.is_finite():
        raise ValueError("not a finite number")
    exp = d.normalize().as_tuple().exponent
    if isinstance(exp, int) and -exp > places:
        raise ValueError(f"{d} has more than {places} decimal places")
    return d


def _to_date(value: Any) -> date:
    if isinstance(value, datetime):
        if value.time() != datetime.min.time():
            raise ValueError(f"expected a date-only value, got {value!r}")
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value.strip())
    raise ValueError(f"unsupported date value {value!r}")


def _to_int(value: Any) -> int:
    d = _to_decimal(value, 0)
    return int(d)


def _parse_sheet(ws: Any, sheet: str, errors: list[str]) -> list[dict[str, Any]]:
    rows_iter = ws.iter_rows(values_only=True)
    try:
        header = [c.strip() if isinstance(c, str) else c for c in next(rows_iter)]
    except StopIteration:
        errors.append(f"{sheet}: sheet is empty")
        return []
    while header and header[-1] is None:
        header.pop()
    if header != SHEETS[sheet]:
        errors.append(f"{sheet}: unexpected header {header}; expected {SHEETS[sheet]}")
        return []
    out: list[dict[str, Any]] = []
    for excel_row, values in enumerate(rows_iter, start=2):
        extra_cells = list(values[len(header):])  # from the ORIGINAL row, before truncation
        values = list(values[: len(header)]) + [None] * (len(header) - len(values))
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in values + extra_cells):
            continue  # fully blank row
        if any(v is not None and not (isinstance(v, str) and not v.strip()) for v in extra_cells):
            errors.append(f"{sheet} row {excel_row}: data outside the expected columns")
        row: dict[str, Any] = {"_row": excel_row}
        for col, raw in zip(header, values, strict=False):
            v = raw.strip() if isinstance(raw, str) else raw
            if v == "":
                v = None
            if v is None:
                if (sheet, col) not in OPTIONAL_COLUMNS:
                    errors.append(f"{sheet} row {excel_row}: required value {col} is empty")
                row[col] = None
                continue
            try:
                if col in DATE_COLUMNS:
                    v = _to_date(v)
                elif col in INT_COLUMNS:
                    v = _to_int(v)
                elif col in DECIMAL_COLUMNS and sheet != "Business_Rules":
                    v = _to_decimal(v, DECIMAL_COLUMNS[col])
                elif not isinstance(v, str):
                    v = str(v)
            except (ValueError, InvalidOperation) as exc:
                errors.append(f"{sheet} row {excel_row}: invalid {col} {raw!r} ({exc})")
                v = None
            allowed = ALLOWED.get((sheet, col))
            if allowed is not None and v is not None and v not in allowed:
                errors.append(f"{sheet} row {excel_row}: unexpected {col} value {v!r}")
            row[col] = v
        out.append(row)
    # Unique primary keys.
    key = PRIMARY_KEYS[sheet]
    seen: set[Any] = set()
    for r in out:
        if r[key] in seen:
            errors.append(f"{sheet}: duplicate {key} {r[key]!r}")
        seen.add(r[key])
    return out


def _check_relationships(wb: Workbook, errors: list[str]) -> None:
    ids = {s: set(wb.by_id(s)) for s in PRIMARY_KEYS}

    def ref(sheet: str, col: str, target: str) -> None:
        for r in wb.sheets[sheet]:
            v = r.get(col)
            if v is not None and v not in ids[target]:
                errors.append(f"{sheet} row {r['_row']}: {col} {v!r} not found in {target}")

    ref("Raw_Materials", "Preferred_Vendor_ID", "Vendors")
    for c, t in (("Requester_ID", "Employees"), ("Approver_ID", "Employees"),
                 ("Vendor_ID", "Vendors"), ("Material_ID", "Raw_Materials")):
        ref("Purchase_Requests", c, t)
    for c, t in (("Vendor_ID", "Vendors"), ("Material_ID", "Raw_Materials"),
                 ("Created_By", "Employees")):
        ref("Purchase_Orders", c, t)
    ref("Sales_Orders", "Customer_ID", "Customers")
    ref("Sales_Orders", "SKU", "Products")
    ref("Production_Orders", "SKU", "Products")
    ref("Production_Orders", "Sales_Order_ID", "Sales_Orders")
    ref("Approval_Log", "Reference_ID", "Purchase_Requests")
    ref("Approval_Log", "Approver_ID", "Employees")

    # Products reference customers by NAME: resolve deterministically, fail if ambiguous.
    names: dict[str, list[str]] = {}
    for c in wb.sheets["Customers"]:
        names.setdefault(c["Customer_Name"], []).append(c["Customer_ID"])
    for p in wb.sheets["Products"]:
        matches = names.get(p["Primary_Customer"], [])
        if len(matches) != 1:
            kind = "ambiguous" if matches else "unresolved"
            errors.append(f"Products row {p['_row']}: Primary_Customer {p['Primary_Customer']!r} "
                          f"is {kind} ({matches})")

    # Polymorphic inventory item: must exist in the master for its declared type.
    materials, products = wb.by_id("Raw_Materials"), wb.by_id("Products")
    for inv in wb.sheets["Inventory"]:
        master = materials if inv["Item_Type"] == "Raw Material" else products
        item = master.get(inv["Item_ID"])
        if item is None:
            errors.append(f"Inventory row {inv['_row']}: {inv['Item_Type']} {inv['Item_ID']!r} "
                          "not found in its master sheet")
            continue
        name = item.get("Material_Name") or item.get("Product_Name")
        if inv["Item_Name"] != name:
            errors.append(f"Inventory row {inv['_row']}: Item_Name {inv['Item_Name']!r} does not "
                          f"match master name {name!r}")
        if inv["Item_Type"] == "Raw Material" and inv["Unit"] != item["Unit"]:
            errors.append(f"Inventory row {inv['_row']}: unit {inv['Unit']!r} differs from "
                          f"material unit {item['Unit']!r}")
        for col in ("On_Hand_Qty", "Target_Stock_Qty", "Reorder_Level"):
            if inv.get(col) is not None and inv[col] < 0:
                errors.append(f"Inventory row {inv['_row']}: negative {col}")

    # Quantities / amounts must be positive / non-negative.
    for sheet, col in (("Purchase_Requests", "Quantity"), ("Purchase_Orders", "Quantity"),
                       ("Sales_Orders", "Quantity"), ("Production_Orders", "Planned_Quantity")):
        for r in wb.sheets[sheet]:
            if r.get(col) is not None and r[col] <= 0:
                errors.append(f"{sheet} row {r['_row']}: {col} must be positive")
    for r in wb.sheets["Raw_Materials"]:
        for col in ("Unit_Cost_AED", "Reorder_Level"):
            if r.get(col) is not None and r[col] < 0:
                errors.append(f"Raw_Materials row {r['_row']}: negative {col}")

    # Arithmetic. Sales orders: line total must equal qty x price (error).
    for so in wb.sheets["Sales_Orders"]:
        if None not in (so["Quantity"], so["Unit_Price_AED"], so["Total_Value_AED"]):
            if so["Quantity"] * so["Unit_Price_AED"] != so["Total_Value_AED"]:
                errors.append(f"Sales_Orders row {so['_row']}: Total_Value_AED != Quantity x "
                              "Unit_Price_AED")
    # PR/PO: totals vs material master cost. A historical price may legitimately
    # differ, so a mismatch is a warning, never a silent correction.
    for sheet in ("Purchase_Requests", "Purchase_Orders"):
        for r in wb.sheets[sheet]:
            m = materials.get(r["Material_ID"])
            if m and None not in (r["Quantity"], r["Total_Value_AED"]):
                if r["Quantity"] * m["Unit_Cost_AED"] != r["Total_Value_AED"]:
                    wb.warnings.append(f"{sheet} {r[PRIMARY_KEYS[sheet]]}: total differs from "
                                       "quantity x current material unit cost")
                if r["Unit"] != m["Unit"]:
                    errors.append(f"{sheet} row {r['_row']}: unit {r['Unit']!r} differs from "
                                  f"material unit {m['Unit']!r}")

    # Approval log: at most one row per (request, level).
    seen: set[tuple[str, str]] = set()
    for a in wb.sheets["Approval_Log"]:
        k = (a["Reference_ID"], a["Approval_Level"])
        if k in seen:
            errors.append(f"Approval_Log row {a['_row']}: duplicate {k}")
        seen.add(k)

    try:
        wb.approval_thresholds = parse_approval_thresholds(wb.by_id("Business_Rules"))
    except ValueError as exc:
        errors.append(f"Business_Rules: {exc}")


_AMOUNT = re.compile(r"AED\s*([0-9][0-9,]*(?:\.[0-9]+)?)")


def _amounts(text: str) -> list[Decimal]:
    return [Decimal(m.replace(",", "")) for m in _AMOUNT.findall(text or "")]


def parse_approval_thresholds(rules: dict[str, dict[str, Any]]) -> dict[str, Decimal]:
    """Derive the approval-stage thresholds from the BR01-BR03 Condition text.
    Returns {level: threshold} where a stage is required when total > threshold.
    Fails if the rules are missing or inconsistent (the importer never guesses)."""
    for rid in ("BR01", "BR02", "BR03"):
        if rid not in rules:
            raise ValueError(f"{rid} missing (approval thresholds derive from it)")
    br01, br02, br03 = (_amounts(rules[r]["Condition"]) for r in ("BR01", "BR02", "BR03"))
    if len(br01) != 1 or len(br02) != 2 or len(br03) != 1:
        raise ValueError("cannot read AED thresholds from BR01-BR03 Condition text")
    finance, senior = br01[0], br03[0]
    if br02 != [finance, senior] or not (0 < finance < senior):
        raise ValueError(f"inconsistent thresholds BR01={br01} BR02={br02} BR03={br03}")
    if "senior" not in (rules["BR03"].get("Expected_Behaviour") or "").lower():
        raise ValueError("BR03 no longer requires a senior approver")
    return {"DEPT_MANAGER": Decimal("0"), "FINANCE_MANAGER": finance, "SENIOR_APPROVER": senior}


def read_workbook(path: Path) -> Workbook:
    if not path.is_file():
        raise FileNotFoundError(
            f"Workbook not found at {path}. Place the original assessment file "
            "Poly_Packaging_Sample_Dataset.xlsx in the repository's requirements/ folder "
            "or set WORKBOOK_PATH."
        )
    digest = file_sha256(path)
    errors: list[str] = []
    xl = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        missing = [s for s in SHEETS if s not in xl.sheetnames]
        if missing:
            raise WorkbookValidationError([f"missing worksheet(s): {missing}"])
        sheets = {name: _parse_sheet(xl[name], name, errors) for name in SHEETS}
    finally:
        xl.close()
    wb = Workbook(path=path, sha256=digest, sheets=sheets)
    if not errors:
        _check_relationships(wb, errors)
    if errors:
        raise WorkbookValidationError(errors)
    return wb
