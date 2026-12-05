"""Read APIs for the business entities and reports (M2).

Routers are deliberately thin: they parse parameters, resolve the business
date and call a service. Every permission, scope and field-level decision is
made inside the services, which the M4 agent tools will call directly.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import AppSettings, BusinessDate, CurrentUser, DbSession
from app.schemas.catalog import (
    CustomerDetail,
    CustomerOut,
    EmployeeDetail,
    EmployeeOut,
    ProductDetail,
    ProductOut,
    RawMaterialDetail,
    RawMaterialOut,
    VendorDetail,
    VendorOut,
)
from app.schemas.common import MAX_PAGE, Page
from app.schemas.finance import InvoiceOut, ReceivablesReport
from app.schemas.inventory import (
    InventoryBalanceDetail,
    InventoryBalanceOut,
    InventorySummary,
    LowStockReport,
)
from app.schemas.procurement import (
    AssignedApproval,
    PendingPurchaseOrdersReport,
    PurchaseOrderDetail,
    PurchaseOrderOut,
    PurchaseRequestDetail,
    PurchaseRequestOut,
)
from app.schemas.reports import Overview, TaskList
from app.schemas.sales import (
    AttentionReport,
    MonthlySalesReport,
    ProductionOrderOut,
    ProductionStatusReport,
    SalesOrderDetail,
    SalesOrderOut,
)
from app.services import catalog, finance, inventory, procurement, reports, sales

router = APIRouter(prefix="/api")

Limit = Annotated[int, Query(ge=1, le=MAX_PAGE)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
Search = Annotated[str | None, Query(max_length=100)]
Filter = Annotated[str | None, Query(max_length=40)]


# ---- master data -------------------------------------------------------------------------

@router.get("/customers", response_model=Page[CustomerOut], tags=["master data"])
def list_customers(user: CurrentUser, db: DbSession, q: Search = None, status: Filter = None,
                   limit: Limit = 100, offset: Offset = 0) -> Page[CustomerOut]:
    return catalog.list_customers(db, user, q=q, status=status, limit=limit, offset=offset)


@router.get("/customers/{customer_id}", response_model=CustomerDetail, tags=["master data"])
def get_customer(customer_id: str, user: CurrentUser, db: DbSession,
                 as_of: BusinessDate) -> CustomerDetail:
    return catalog.get_customer(db, user, customer_id, as_of=as_of)


@router.get("/vendors", response_model=Page[VendorOut], tags=["master data"])
def list_vendors(user: CurrentUser, db: DbSession, q: Search = None, status: Filter = None,
                 limit: Limit = 100, offset: Offset = 0) -> Page[VendorOut]:
    return catalog.list_vendors(db, user, q=q, status=status, limit=limit, offset=offset)


@router.get("/vendors/{vendor_id}", response_model=VendorDetail, tags=["master data"])
def get_vendor(vendor_id: str, user: CurrentUser, db: DbSession) -> VendorDetail:
    return catalog.get_vendor(db, user, vendor_id)


@router.get("/products", response_model=Page[ProductOut], tags=["master data"])
def list_products(user: CurrentUser, db: DbSession, q: Search = None, status: Filter = None,
                  limit: Limit = 100, offset: Offset = 0) -> Page[ProductOut]:
    return catalog.list_products(db, user, q=q, status=status, limit=limit, offset=offset)


@router.get("/products/{sku}", response_model=ProductDetail, tags=["master data"])
def get_product(sku: str, user: CurrentUser, db: DbSession, as_of: BusinessDate) -> ProductDetail:
    return catalog.get_product(db, user, sku, as_of=as_of)


@router.get("/raw-materials", response_model=Page[RawMaterialOut], tags=["master data"])
def list_raw_materials(user: CurrentUser, db: DbSession, as_of: BusinessDate, q: Search = None,
                       limit: Limit = 100, offset: Offset = 0) -> Page[RawMaterialOut]:
    return catalog.list_raw_materials(db, user, as_of=as_of, q=q, limit=limit, offset=offset)


@router.get("/raw-materials/{material_id}", response_model=RawMaterialDetail, tags=["master data"])
def get_raw_material(material_id: str, user: CurrentUser, db: DbSession,
                     as_of: BusinessDate) -> RawMaterialDetail:
    return catalog.get_raw_material(db, user, material_id, as_of=as_of)


@router.get("/employees", response_model=Page[EmployeeOut], tags=["master data"])
def list_employees(user: CurrentUser, db: DbSession, q: Search = None, department: Filter = None,
                   limit: Limit = 100, offset: Offset = 0) -> Page[EmployeeOut]:
    return catalog.list_employees(db, user, q=q, department=department, limit=limit, offset=offset)


@router.get("/employees/{employee_id}", response_model=EmployeeDetail, tags=["master data"])
def get_employee(employee_id: str, user: CurrentUser, db: DbSession) -> EmployeeDetail:
    return catalog.get_employee(db, user, employee_id)


# ---- inventory ---------------------------------------------------------------------------

@router.get("/inventory", response_model=Page[InventoryBalanceOut], tags=["inventory"])
def list_inventory(user: CurrentUser, db: DbSession,
                   item_type: Literal["RAW_MATERIAL", "FINISHED_GOOD"] | None = None,
                   warehouse: Filter = None, q: Search = None, limit: Limit = 100,
                   offset: Offset = 0) -> Page[InventoryBalanceOut]:
    return inventory.list_balances(db, user, item_type=item_type, warehouse=warehouse, q=q,
                                   limit=limit, offset=offset)


@router.get("/inventory/summary", response_model=InventorySummary, tags=["inventory"])
def inventory_summary(user: CurrentUser, db: DbSession, as_of: BusinessDate) -> InventorySummary:
    return inventory.inventory_summary(db, user, as_of=as_of)


@router.get("/inventory/{inventory_id}", response_model=InventoryBalanceDetail, tags=["inventory"])
def get_inventory(inventory_id: str, user: CurrentUser, db: DbSession) -> InventoryBalanceDetail:
    return inventory.get_balance(db, user, inventory_id)


# ---- procurement -------------------------------------------------------------------------

@router.get("/purchase-requests", response_model=Page[PurchaseRequestOut], tags=["procurement"])
def list_purchase_requests(user: CurrentUser, db: DbSession, status: Filter = None,
                           open_only: bool = False, mine: bool = False, limit: Limit = 100,
                           offset: Offset = 0) -> Page[PurchaseRequestOut]:
    return procurement.list_purchase_requests(db, user, status=status, open_only=open_only,
                                              mine=mine, limit=limit, offset=offset)


@router.get("/purchase-requests/{pr_id}", response_model=PurchaseRequestDetail,
            tags=["procurement"])
def get_purchase_request(pr_id: str, user: CurrentUser, db: DbSession) -> PurchaseRequestDetail:
    return procurement.get_purchase_request(db, user, pr_id)


@router.get("/approvals/assigned", response_model=list[AssignedApproval], tags=["procurement"])
def assigned_approvals(user: CurrentUser, db: DbSession) -> list[AssignedApproval]:
    return procurement.assigned_approvals(db, user)


@router.get("/purchase-orders", response_model=Page[PurchaseOrderOut], tags=["procurement"])
def list_purchase_orders(user: CurrentUser, db: DbSession, as_of: BusinessDate,
                         status: Filter = None, open_only: bool = False,
                         overdue_only: bool = False, vendor_id: Filter = None,
                         material_id: Filter = None, limit: Limit = 100,
                         offset: Offset = 0) -> Page[PurchaseOrderOut]:
    return procurement.list_purchase_orders(db, user, as_of=as_of, status=status,
                                            open_only=open_only, overdue_only=overdue_only,
                                            vendor_id=vendor_id, material_id=material_id,
                                            limit=limit, offset=offset)


@router.get("/purchase-orders/{po_id}", response_model=PurchaseOrderDetail, tags=["procurement"])
def get_purchase_order(po_id: str, user: CurrentUser, db: DbSession,
                       as_of: BusinessDate) -> PurchaseOrderDetail:
    return procurement.get_purchase_order(db, user, po_id, as_of=as_of)


# ---- sales and production ----------------------------------------------------------------

@router.get("/sales-orders", response_model=Page[SalesOrderOut], tags=["sales"])
def list_sales_orders(user: CurrentUser, db: DbSession, as_of: BusinessDate, status: Filter = None,
                      customer_id: Filter = None, attention_only: bool = False,
                      limit: Limit = 100, offset: Offset = 0) -> Page[SalesOrderOut]:
    return sales.list_sales_orders(db, user, as_of=as_of, status=status, customer_id=customer_id,
                                   attention_only=attention_only, limit=limit, offset=offset)


@router.get("/sales-orders/{so_id}", response_model=SalesOrderDetail, tags=["sales"])
def get_sales_order(so_id: str, user: CurrentUser, db: DbSession,
                    as_of: BusinessDate) -> SalesOrderDetail:
    return sales.get_sales_order(db, user, so_id, as_of=as_of)


@router.get("/production-orders", response_model=Page[ProductionOrderOut], tags=["production"])
def list_production_orders(user: CurrentUser, db: DbSession, as_of: BusinessDate,
                           status: Filter = None, limit: Limit = 100,
                           offset: Offset = 0) -> Page[ProductionOrderOut]:
    return sales.list_production_orders(db, user, as_of=as_of, status=status, limit=limit,
                                        offset=offset)


@router.get("/production-orders/{mo_id}", response_model=ProductionOrderOut, tags=["production"])
def get_production_order(mo_id: str, user: CurrentUser, db: DbSession,
                         as_of: BusinessDate) -> ProductionOrderOut:
    return sales.get_production_order(db, user, mo_id, as_of=as_of)


# ---- finance (finance:read only) ---------------------------------------------------------

@router.get("/finance/receivables", response_model=ReceivablesReport, tags=["finance"])
def receivables(user: CurrentUser, db: DbSession, as_of: BusinessDate) -> ReceivablesReport:
    return finance.receivables_report(db, user, as_of=as_of)


@router.get("/finance/invoices", response_model=Page[InvoiceOut], tags=["finance"])
def list_invoices(user: CurrentUser, db: DbSession, as_of: BusinessDate,
                  customer_id: Filter = None, status: Filter = None,
                  outstanding_only: bool = False, limit: Limit = 100,
                  offset: Offset = 0) -> Page[InvoiceOut]:
    return finance.list_invoices(db, user, as_of=as_of, customer_id=customer_id, status=status,
                                 outstanding_only=outstanding_only, limit=limit, offset=offset)


@router.get("/finance/invoices/{invoice_id}", response_model=InvoiceOut, tags=["finance"])
def get_invoice(invoice_id: str, user: CurrentUser, db: DbSession,
                as_of: BusinessDate) -> InvoiceOut:
    return finance.get_invoice(db, user, invoice_id, as_of=as_of)


# ---- reports -----------------------------------------------------------------------------

@router.get("/reports/overview", response_model=Overview, tags=["reports"])
def overview(user: CurrentUser, db: DbSession, as_of: BusinessDate,
             settings: AppSettings) -> Overview:
    return reports.overview(db, user, as_of=as_of, timezone=settings.business_timezone)


@router.get("/reports/tasks", response_model=TaskList, tags=["reports"])
def tasks(user: CurrentUser, db: DbSession, as_of: BusinessDate, settings: AppSettings) -> TaskList:
    return reports.derive_tasks(db, user, as_of=as_of, timezone=settings.business_timezone)


@router.get("/reports/low-stock", response_model=LowStockReport, tags=["reports"])
def low_stock(user: CurrentUser, db: DbSession, as_of: BusinessDate,
              include_sufficient: bool = False) -> LowStockReport:
    return inventory.low_stock_report(db, user, as_of=as_of, include_sufficient=include_sufficient)


@router.get("/reports/pending-purchase-orders", response_model=PendingPurchaseOrdersReport,
            tags=["reports"])
def pending_purchase_orders(user: CurrentUser, db: DbSession,
                            as_of: BusinessDate) -> PendingPurchaseOrdersReport:
    return procurement.pending_purchase_orders(db, user, as_of=as_of)


@router.get("/reports/orders-requiring-attention", response_model=AttentionReport,
            tags=["reports"])
def orders_requiring_attention(user: CurrentUser, db: DbSession, as_of: BusinessDate,
                               settings: AppSettings) -> AttentionReport:
    return sales.orders_requiring_attention(db, user, as_of=as_of,
                                            timezone=settings.business_timezone)


@router.get("/reports/monthly-sales", response_model=MonthlySalesReport, tags=["reports"])
def monthly_sales(user: CurrentUser, db: DbSession, as_of: BusinessDate, settings: AppSettings,
                  month: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None
                  ) -> MonthlySalesReport:
    return sales.monthly_sales(db, user, as_of=as_of, timezone=settings.business_timezone,
                               month=month)


@router.get("/reports/production-status", response_model=ProductionStatusReport, tags=["reports"])
def production_status(user: CurrentUser, db: DbSession,
                      as_of: BusinessDate) -> ProductionStatusReport:
    return sales.production_status(db, user, as_of=as_of)
