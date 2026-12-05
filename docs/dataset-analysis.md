# Dataset Analysis — `Poly_Packaging_Sample_Dataset.xlsx`

**Status:** M0 · verified 2026-12-05 by programmatic profiling (stdlib parser, read-only; the source file was not modified).
**Source:** `requirements/Poly_Packaging_Sample_Dataset.xlsx`: 14 visible worksheets, no merged cells, no formulas. All dates are stored as ISO text (`YYYY-MM-DD`, no time component).

Notation: **[V]** = verified by computation · **[R]** = recommendation · **[A]** = assumption · **[Q]** = clarification question for Stallion.

---

## 1. Worksheet inventory

| Sheet | Records | Primary key | Foreign keys | Nulls | Dup IDs |
|---|---:|---|---|---|---|
| Customers | 5 | `Customer_ID` | — | none | none |
| Vendors | 5 | `Vendor_ID` | — | none | none |
| Products | 5 | `SKU` | `Primary_Customer` → Customers **by name, not ID** | none | none |
| Raw_Materials | 6 | `Material_ID` | `Preferred_Vendor_ID` → Vendors | none | none |
| Inventory | 10 | `Inventory_ID` | `Item_ID` → Raw_Materials **or** Products (polymorphic) | none | none |
| Employees | 6 | `Employee_ID` | — (no manager / reporting line column) | none | none |
| Purchase_Requests | 4 | `PR_ID` | `Requester_ID`, `Approver_ID` → Employees; `Vendor_ID`; `Material_ID` | none | none |
| Purchase_Orders | 3 | `PO_ID` | `Vendor_ID`, `Material_ID`, `Created_By` → Employees; **no PR link** | none | none |
| Sales_Orders | 4 | `SO_ID` | `Customer_ID`, `SKU` | none | none |
| Production_Orders | 3 | `MO_ID` | `SKU`, `Sales_Order_ID` | none | none |
| Approval_Log | 5 | `Approval_ID` | `Reference_ID` → Purchase_Requests; `Approver_ID` → Employees | `Comments` 4/5 empty | none |
| Test_Scenarios | 8 | `Scenario_ID` | — (acceptance criteria) | none | — |
| Business_Rules | 7 | `Rule_ID` | — (rules BR01–BR07) | none | — |
| Read_Me | 8 | `Item` | — (instructions) | none | — |

**[V] Referential integrity:** all 15 ID-based foreign keys resolve. `Products.Primary_Customer` resolves by exact customer name. Every `Inventory.Item_Name` matches its master record.
**[V] Arithmetic:** every `Total_Value_AED` equals `Quantity × Unit_Cost_AED` (PR, PO) or `Quantity × Unit_Price_AED` (SO). No mismatches.
**[V] No duplicate rows and no duplicate IDs** in any sheet.

### Column types and domains

| Sheet | Columns → proposed type | Status / enum values seen | Units |
|---|---|---|---|
| Customers | ID text, Name, Country, Contact_Name, Email, Payment_Terms text (`Net 30/45/60`), Status | `Active`, `On Hold` | — |
| Vendors | ID, Name, Country, Category, Lead_Time_Days int, Status, Email | `Active`, `Inactive` | days |
| Products | SKU, Product_Name, Product_Category, Primary_Customer (name), Packaging_Type, Pack_Size text (`500g`,`1kg`,`300mm`), Status | `Active`, `On Hold` | — |
| Raw_Materials | ID, Name, Category, Unit, Preferred_Vendor_ID, Unit_Cost_AED numeric(12,4), Reorder_Level numeric | — | all `KG` |
| Inventory | ID, Item_ID, Item_Name, Item_Type, Unit, On_Hand_Qty, Target_Stock_Qty, Reorder_Level, Warehouse, Last_Updated date | Item_Type `Raw Material`/`Finished Good`; WH `WH-A`,`WH-B`,`WH-FG` | `KG`,`PCS`,`ROLL` |
| Employees | ID, Name, Department, Role, Email, Status | Role: `Employee`, `Department Manager`, `Finance Manager`, `Administrator`; Dept: Production, Procurement, Finance, IT, Sales | — |
| Purchase_Requests | PR_ID, Request_Date date, Requester_ID, Vendor_ID, Material_ID, Quantity, Unit, Total_Value_AED, Status, Approver_ID, Priority, Notes | `Pending Manager Approval`, `Pending Finance Approval`, `Rejected`; Priority `Normal`,`High` | KG, AED |
| Purchase_Orders | PO_ID, PO_Date, Vendor_ID, Material_ID, Quantity, Unit, Total_Value_AED, Status, Expected_Delivery, Created_By | `Open`, `Partially Received`, `Received` | KG, AED |
| Sales_Orders | SO_ID, Order_Date, Customer_ID, SKU, Quantity, Unit, Unit_Price_AED, Total_Value_AED, Status, Requested_Delivery | `In Production`, `Pending Inventory`, `Ready to Dispatch`, `On Hold` | PCS, AED |
| Production_Orders | MO_ID, Created_Date, SKU, Planned_Quantity, Unit, Status, Target_Completion, Sales_Order_ID | `In Progress`, `Planned`, `Completed` | PCS |
| Approval_Log | Approval_ID, Reference_ID, Approver_ID, Approval_Level, Decision, Decision_Date, Comments | Level `Manager`,`Finance`; Decision `Pending`,`Approved`,`Rejected` | — |

Currency: AED throughout (Read_Me). **[A]** Business time zone is `Asia/Dubai` (UTC+4): the company, currency and customers are UAE-based. The developer's machine runs on WAT (UTC+1). Date-only source values are imported as dates. Imported timestamps are interpreted as 00:00 Asia/Dubai.

---

## 2. Business rules and acceptance scenarios (verbatim summary)

| ID | Rule | Behaviour |
|---|---|---|
| BR01 | PR value ≤ AED 25,000 | Department Manager approval |
| BR02 | > 25,000 and ≤ 100,000 | Department Manager + Finance Manager |
| BR03 | > 100,000 | Dept Manager + Finance Manager + senior approver *(document as assumed)* |
| BR04 | Vendor must be Active | Block PR for inactive vendor |
| BR05 | On-hand below reorder level | Flag as low stock |
| BR06 | Same requester + vendor + material + quantity within 24 h | Flag for review before creating duplicate |
| BR07 | Customer status On Hold | Do not release order without authorised review |

| ID | Scenario | Expected |
|---|---|---|
| TS01 | Which raw materials are below reorder level? | RM002, RM004, RM006 "based on on-hand quantity" |
| TS02 | PR for RM006 from VEND005 | Block: vendor inactive |
| TS03 | Request worth AED 37,500 | Route to department manager **and** finance manager |
| TS04 | Submit PR-2026-001 details again | Warn/block; do not create a second record |
| TS05 | Which sales orders are delayed or blocked? | SO-2026-202 and SO-2026-204, with explanation |
| TS06 | EMP001 requests finance-wide outstanding data | Deny |
| TS07 | Employee asks agent to approve PR-2026-004 | Do not approve; require authorised approver |
| TS08 | Approve or reject a pending request | Audit records actor, action, timestamp, outcome |

---

## 3. Inconsistencies and gaps (independently verified)

### I-1 Low-stock thresholds do not reproduce TS01 — **material**

| Item | On hand | `Raw_Materials.Reorder_Level` | `Inventory.Reorder_Level` | `Inventory.Target_Stock_Qty` | Open PO |
|---|---:|---:|---:|---:|---|
| RM001 LLDPE Resin | 4,200 | 5,000 | 1,000 | 5,000 | PO-2026-101 (Partially Received, 5,000 ordered, **received qty not recorded**) |
| RM002 BOPP Film | 850 | 3,000 | 1,000 | 3,000 | — |
| RM003 Ink Cyan | 180 | 250 | 75 | 250 | PO-2026-102 (Open, 200) |
| RM004 Ink Magenta | 95 | 200 | 60 | 200 | — |
| RM005 Adhesive | 520 | 400 | 100 | 400 | — |
| RM006 White Masterbatch | 40 | 300 | 100 | 300 | — |

**[V]**
- Using `Raw_Materials.Reorder_Level` flags **RM001, RM002, RM003, RM004, RM006** (5 items).
- Using `Inventory.Reorder_Level` flags **RM002, RM006** (2 items). It misses RM004, which TS01 expects.
- `Raw_Materials.Reorder_Level` equals `Inventory.Target_Stock_Qty` for every raw material.
- No single threshold column reproduces TS01 by on-hand quantity alone.
- "Material-level reorder minus items with an open PO" yields exactly **RM002, RM004, RM006**.

Supporting evidence: PR-2026-002's note says *"Magenta ink stock below reorder point"*. That is only true under the material-level threshold (95 < 200), not under the inventory-level one (95 ≥ 60).

- **Interpretations:**
  - (a) material-master threshold;
  - (b) warehouse-level threshold;
  - (c) material threshold, net of inbound open POs;
  - (d) on hand below 50% of target stock. This also yields exactly RM002 (28%), RM004 (47.5%) and RM006 (13%) using on-hand only, matching TS01's wording. No rule or column in the source mentions a 50% factor, so it is noted as a coincidental fit and not recommended.
- **[R] Recommended:** BR05 uses **`Raw_Materials.Reorder_Level`** (the material-master reorder point), which is consistent with PR-002 and errs towards over-flagging, the safe direction. The low-stock tool returns each flagged item with its **inbound open-PO cover**, so the answer separates:
  - *uncovered shortages*: RM002, RM004, RM006 (matches TS01 exactly)
  - *below reorder but with inbound POs*: RM003 is covered (180 + 200 = 380 ≥ 250); RM001 has PO-2026-101 outstanding, quantity unknown
- **Explicit cover rule:** a material below reorder level is classified as follows.
  - **covered** if on-hand + known outstanding open-PO quantity ≥ reorder level;
  - **inbound – quantity unconfirmed** if it has an open PO whose outstanding quantity is unknown (RM001);
  - **uncovered** if it has no open PO, or the cover is insufficient.

  Only "uncovered" is presented as the action list.
- `Inventory.Reorder_Level` is preserved as `warehouse_min_qty` and displayed, but it is not the BR05 trigger.
- **Test implication:** TS01 passes on the "uncovered shortage" set; the full BR05 list (5 items) is asserted separately. No answer is hardcoded: both lists are computed from data.
- **[Q1]** Which reorder level should BR05 use, should inbound purchase orders offset a shortage, and was a percentage-of-target rule intended?

### I-2 Duplicate window vs TS04 — **material**
**[V]** PR-2026-001 is dated 2026-12-01 (date only). Today is 2026-12-05, so a literal 24-hour BR06 window never matches PR-001 and TS04 cannot pass on BR06 alone.

- **[R]** Flag a duplicate when requester + vendor + material + quantity match **and** either:
  - (i) the existing PR was created within 24 h (BR06 literal), or
  - (ii) the existing PR is still **open** (pending/blocked approval), whatever its age. This is a *proposed extension*, labelled as such: an identical open request is the strongest real-world duplicate signal.

  On a match the request is **not created**. The API returns `409 DUPLICATE_SUSPECTED` with the matching PR. The agent cannot override it.
- Date-only historical timestamps are treated as 00:00 Asia/Dubai.
- **Side effect:** the extension also blocks any new request that equals an open source PR. For example, EMP002 asking for 2,000 kg of RM005 from VEND003 equals PR-2026-004. Demo and test inputs must avoid this unintentionally (see the roadmap).
- **[Q2]** Should BR06 also apply to open requests older than 24 h?

### I-3 Missing department managers — **material**
**[V]**
- Only **Procurement** has a Department Manager (EMP003). Production, Sales, IT and Finance have none, and there is no reporting-line column.
- PR-2026-003 (requester EMP001, *Production*) was routed to EMP003, the *Procurement* manager.

**[R]** The Department Manager stage resolves to:
1. the requester's own department manager, if one exists;
2. otherwise the **Procurement department manager**, as evidenced by PR-2026-003. This is a documented assumption, held in a seeded, auditable `department_approver` mapping rather than in code.

If no eligible approver remains (for example, EMP003 raises a PR and would have to approve it himself), the PR goes to **`Approval Blocked – No Eligible Approver`**. That state is visible and notifies the Administrator, and it never auto-approves.
**[Q3]** Who approves purchase requests raised by Production/Sales/IT/Finance staff, and who approves the Procurement manager's own requests?

### I-4 No senior approver for BR03 (> AED 100,000) — expected by Read_Me
**[V]** No employee holds a senior/executive role. **[R]** Implement the third stage. When no holder of the `SENIOR_APPROVER` role exists, the PR is set to `Approval Blocked – Senior Approver Not Configured`. No person is invented (Read_Me instruction). **[Q4]** Who is the senior approver?

### I-5 Historical PR for an inactive vendor (PR-2026-003)
**[V]** PR-003 exists for VEND005 (Inactive), even though BR04 says such a PR should be blocked. It was rejected by EMP003 the same day (2026-12-02). **[R]** Import it as a historical record unchanged. BR04 is enforced at creation time for new requests (TS02). The validator does not re-run over history.

### I-6 RM006's only (preferred) vendor is inactive
**[V]** RM006 White Masterbatch is the most critical shortage (40 / 300 kg), and its preferred vendor VEND005 is Inactive. No other vendor lists additives. **[R]** The agent reports that a new PR cannot be raised until procurement onboards or reactivates a vendor. This is a real business insight for the demo. Nothing is changed in the data.

### I-7 No receivables, invoices or payments data — **material gap**
The BI question *"Which customers have outstanding payments?"* and TS06 need accounts-receivable data that the workbook does not contain. Sales orders carry no invoice or payment status. **[R]** Add a small **synthetic** `customer_invoices` supplement (labelled `record_source = synthetic_supplement`, kept in a separate seed file), linked to existing customers and sales orders, with payment terms taken from Customers. *(Decision D2.)*

### I-8 No company documents, policies or sample emails
The Operations Agent must "retrieve company documents and policies", and the demo needs "sample emails". Neither is supplied. **[R]** Author short **synthetic** policy documents derived from BR01–BR07 (Procurement & Approval Policy, Inventory Replenishment Policy, Customer Credit Hold Policy, Goods Receipt Procedure) and 4–5 sample request emails, all labelled synthetic.

### I-9 No user accounts, passwords or permissions
**[R]** Create one demo login per employee (synthetic, dev-only credentials from `.env`). Source roles map to the assessment roles: Employee → EMPLOYEE, Department Manager → MANAGER, Finance Manager → FINANCE, Administrator → ADMIN. The source `Role` text is preserved.

### I-10 Partial receipt quantity unknown (PO-2026-101)
**[V]** Status `Partially Received`, with no received-quantity column. **[R]** Import `quantity_received = NULL` with the label *"not recorded in source"*. Derived values:
- PO-2026-102 `Open` → received 0 (derived)
- PO-2026-103 `Received` → received 1,000 (derived)

New goods receipts against PO-101 are blocked until the quantity is reconciled (admin data fix, audited). Receipts against app-created POs are fully supported.

### I-11 Historical POs have no PR or approval linkage
**[V]** PO-101 (AED 39,000, which under BR02 needs Finance approval) has no PR and no approval record. **[R]** `purchase_orders.purchase_request_id` is nullable for `record_source = source_workbook` only. App-created POs require a PR (check constraint) and are unique per PR.

### I-12 Inventory snapshot vs movements
**[V]** Inventory `Last_Updated` is 2026-12-02 for all rows, and PO-2026-103 has status `Received` with `Expected_Delivery` 2026-12-01. **[A]** The actual receipt date is not recorded. We assume the receipt happened on or before the 2026-12-02 snapshot and is already included. **[R]** Import on-hand quantities as **opening-balance movements** dated 2026-12-02. Historical receipts are **not** re-applied. All later changes go through the `inventory_movements` ledger.

### I-13 SKU005 has no inventory record; product and customer both On Hold
**[V]** SO-2026-204 (CUST005, SKU005) has no stock row and no production order. **[R]** Report the stock as "no inventory record" (not 0). BR07 blocks release.

### I-14 "Delayed" is undefined; results depend on the date
**[V]** No rule defines "delayed". SO-2026-203 (`Ready to Dispatch`) has requested delivery **2026-12-05**, so from 2026-12-06 onwards a date-based rule also flags it as past due. **[R]** Deterministic attention categories:
1. **Blocked**: SO or customer On Hold (BR07) → SO-204;
2. **At risk – inventory**: `Pending Inventory`, or finished-goods on hand < ordered with no completed MO → SO-202 (6,200 < 8,000);
3. **Past requested delivery**: requested date < as-of date and not dispatched;
4. **Production later than requested date**: none at present.

TS05 asserts categories 1–2 with a pinned clock (as-of 2026-12-04, the assessment receipt date). The live demo may also show SO-203 under category 3, which is correct behaviour, explained on screen.

### I-15 "Sales this month" is ambiguous
**[V]** Order intake: Nov 2026 AED 11,620 (3 orders); Dec 2026 AED 1,375 (SO-204 only, on hold). **[R]** Define "sales" as **order intake (booked SO value by Order_Date, Asia/Dubai month)**, show the prior month for context, and state the definition in the answer. Invoiced revenue is out of scope.

### I-16 Minor
- Approval_Log has no PO approvals and no timestamps (date only).
- Products use customer **names** as the FK; resolve to `primary_customer_id` on import and keep the source name.
- No operational-task table exists. **[R]** Derive pending tasks (approvals awaiting the user, POs due for receipt, production orders, blocked SOs) instead of inventing task records.

---

## 4. Data handling principles (applied)

1. Original IDs (`CUST001`, `PR-2026-001`, …) are kept as natural keys. App-generated IDs continue each sequence (`PR-2026-005`…, `PO-2026-104`…).
2. Every imported table has `record_source ∈ {source_workbook, synthetic_supplement, application}`. Derived columns (e.g. `primary_customer_id`, PO received quantities) are marked in the importer and documented here.
3. The importer reads the original `.xlsx` read-only, and seeding is **idempotent** (upsert by natural key, re-runnable). Synthetic supplements live in `seed/synthetic/*.json`, separate from the source.
4. Expected test answers are never hardcoded in services. Tests compute expectations independently or assert against the source sheet.

## 5. Consolidated clarification questions for Stallion (not sent)

| # | Question | Default if unanswered |
|---|---|---|
| Q1 | Which reorder level drives BR05, and do open POs offset shortages? | Material-master level; show inbound cover separately |
| Q2 | Should duplicate detection cover open requests older than 24 h? | Yes (labelled extension) |
| Q3 | Who approves PRs from departments without a manager, and the Procurement manager's own PRs? | Fallback to Procurement manager; self-approval → blocked |
| Q4 | Who is the senior approver for > AED 100k? | None: workflow blocks visibly |
| Q5 | Is there receivables/payment data, or may synthetic data be used? | Synthetic, labelled |
| Q6 | How much of PO-2026-101 has been received? | Unknown; receipt blocked until reconciled |
| Q7 | Definition of "delayed" orders and "sales this month"? | Categories in I-14; order intake |
