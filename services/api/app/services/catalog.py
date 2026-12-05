"""Master-data read services: customers, vendors, products, raw materials and
the employee directory.

Related entities are only embedded when the caller holds the permission for
them (e.g. a customer's receivables need ``finance:read``), so a detail view
cannot be used to bypass a restriction enforced elsewhere.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.models import (
    Customer,
    Department,
    DepartmentApprover,
    Employee,
    Product,
    ProductionOrder,
    PurchaseOrder,
    RawMaterial,
    UserAccount,
    Vendor,
)
from app.schemas.catalog import (
    CustomerDetail,
    CustomerOut,
    EmployeeAccount,
    EmployeeDetail,
    EmployeeOut,
    OrderLine,
    ProductDetail,
    ProductOut,
    RawMaterialDetail,
    RawMaterialOut,
    VendorDetail,
    VendorOut,
)
from app.schemas.common import MAX_PAGE, Page, Ref
from app.services import finance, inventory, sales
from app.services.access import commercial, commercial_restrictions, not_found, require
from app.services.auth import AuthContext

VALUE = ["total_value_aed"]


def _page(db: Session, stmt: Select, order, limit: int, offset: int):  # type: ignore[no-untyped-def]
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    limit = min(limit, MAX_PAGE)
    return db.scalars(stmt.order_by(*order).limit(limit).offset(offset)).all(), total, limit


def _search(stmt: Select, q: str | None, *cols):  # type: ignore[no-untyped-def]
    if not q or not q.strip():
        return stmt
    like = f"%{q.strip()}%"
    return stmt.where(or_(*(c.ilike(like) for c in cols)))


# ---- customers ---------------------------------------------------------------------------

def _customer_out(ctx: AuthContext, c: Customer) -> dict:
    return dict(customer_id=c.customer_id, name=c.name, country=c.country,
                contact_name=c.contact_name, email=c.email,
                payment_terms=commercial(ctx, c.payment_terms), status=c.status,
                on_hold=c.status == "On Hold", record_source=c.record_source)


def list_customers(db: Session, ctx: AuthContext, *, q: str | None = None, status: str | None = None,
                   limit: int = 100, offset: int = 0) -> Page[CustomerOut]:
    require(db, ctx, Permission.CATALOG_READ, resource="customers")
    stmt = _search(select(Customer), q, Customer.customer_id, Customer.name)
    if status:
        stmt = stmt.where(Customer.status == status)
    rows, total, limit = _page(db, stmt, [Customer.customer_id], limit, offset)
    return Page[CustomerOut](items=[CustomerOut(**_customer_out(ctx, c)) for c in rows], total=total,
                             limit=limit, offset=offset,
                             restricted_fields=commercial_restrictions(ctx, ["payment_terms"]))


def get_customer(db: Session, ctx: AuthContext, customer_id: str, *, as_of: date) -> CustomerDetail:
    require(db, ctx, Permission.CATALOG_READ, resource="customer")
    c = db.get(Customer, customer_id)
    if c is None:
        raise not_found("customer", customer_id)
    restricted = commercial_restrictions(ctx, ["payment_terms", "sales_orders.total_value_aed"])
    orders: list[OrderLine] = []
    if ctx.has(Permission.SALES_READ):
        for so in sales.evaluate_orders(db, ctx, as_of=as_of, customer_id=customer_id):
            orders.append(OrderLine(id=so.so_id, date=so.order_date, status=so.status,
                                    item=so.product, quantity=so.quantity, unit=so.unit,
                                    total_value_aed=so.total_value_aed,
                                    due_date=so.requested_delivery,
                                    attention_level=so.attention.level.value))
    else:
        restricted.append("sales_orders")
    receivable = None
    if ctx.has(Permission.FINANCE_READ):
        rep = finance.receivables_report(db, ctx, as_of=as_of, customer_id=customer_id)
        receivable = rep.customers[0] if rep.customers else None
    else:
        restricted.append("receivables")
    products = db.scalars(select(Product).where(Product.primary_customer_id == customer_id)
                          .order_by(Product.sku)).all()
    return CustomerDetail(
        **_customer_out(ctx, c),
        products=[Ref(id=p.sku, name=p.product_name, status=p.status) for p in products],
        sales_orders=orders, receivables=receivable, restricted_fields=restricted,
        hold_note=sales.HOLD_NOTE if c.status == "On Hold" else None)


# ---- vendors -----------------------------------------------------------------------------

def _vendor_out(v: Vendor) -> dict:
    return dict(vendor_id=v.vendor_id, name=v.name, country=v.country, category=v.category,
                lead_time_days=v.lead_time_days, status=v.status, active=v.status == "Active",
                email=v.email, record_source=v.record_source)


def list_vendors(db: Session, ctx: AuthContext, *, q: str | None = None, status: str | None = None,
                 limit: int = 100, offset: int = 0) -> Page[VendorOut]:
    require(db, ctx, Permission.CATALOG_READ, resource="vendors")
    stmt = _search(select(Vendor), q, Vendor.vendor_id, Vendor.name, Vendor.category)
    if status:
        stmt = stmt.where(Vendor.status == status)
    rows, total, limit = _page(db, stmt, [Vendor.vendor_id], limit, offset)
    return Page[VendorOut](items=[VendorOut(**_vendor_out(v)) for v in rows], total=total,
                           limit=limit, offset=offset)


def get_vendor(db: Session, ctx: AuthContext, vendor_id: str) -> VendorDetail:
    require(db, ctx, Permission.CATALOG_READ, resource="vendor")
    v = db.get(Vendor, vendor_id)
    if v is None:
        raise not_found("vendor", vendor_id)
    mats = db.scalars(select(RawMaterial).where(RawMaterial.preferred_vendor_id == vendor_id)
                      .order_by(RawMaterial.material_id)).all()
    restricted = commercial_restrictions(ctx, ["purchase_orders.total_value_aed"])
    pos: list[OrderLine] = []
    if ctx.has(Permission.PURCHASE_ORDER_READ):
        names = {m.material_id: m.name for m in db.scalars(select(RawMaterial))}
        for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.vendor_id == vendor_id)
                             .order_by(PurchaseOrder.po_date.desc(), PurchaseOrder.po_id.desc())):
            pos.append(OrderLine(id=po.po_id, date=po.po_date, status=po.status,
                                 item=Ref(id=po.material_id, name=names.get(po.material_id, "")),
                                 quantity=po.quantity, unit=po.unit,
                                 total_value_aed=commercial(ctx, po.total_value_aed),
                                 due_date=po.expected_delivery))
    else:
        restricted.append("purchase_orders")
    return VendorDetail(
        **_vendor_out(v), preferred_for_materials=[Ref(id=m.material_id, name=m.name) for m in mats],
        purchase_orders=pos, restricted_fields=restricted,
        status_note=None if v.status == "Active" else
        "BR04: new purchase requests for an inactive vendor are blocked.")


# ---- products ----------------------------------------------------------------------------

def _product_out(p: Product, customers: dict[str, Customer]) -> dict:
    c = customers.get(p.primary_customer_id or "")
    return dict(sku=p.sku, product_name=p.product_name, product_category=p.product_category,
                primary_customer=Ref(id=c.customer_id, name=c.name, status=c.status) if c else None,
                source_primary_customer_name=p.source_primary_customer_name,
                packaging_type=p.packaging_type, pack_size=p.pack_size, status=p.status,
                record_source=p.record_source)


def list_products(db: Session, ctx: AuthContext, *, q: str | None = None, status: str | None = None,
                  limit: int = 100, offset: int = 0) -> Page[ProductOut]:
    require(db, ctx, Permission.CATALOG_READ, resource="products")
    stmt = _search(select(Product), q, Product.sku, Product.product_name, Product.product_category)
    if status:
        stmt = stmt.where(Product.status == status)
    rows, total, limit = _page(db, stmt, [Product.sku], limit, offset)
    customers = {c.customer_id: c for c in db.scalars(select(Customer))}
    return Page[ProductOut](items=[ProductOut(**_product_out(p, customers)) for p in rows],
                            total=total, limit=limit, offset=offset)


def get_product(db: Session, ctx: AuthContext, sku: str, *, as_of: date) -> ProductDetail:
    require(db, ctx, Permission.CATALOG_READ, resource="product")
    p = db.get(Product, sku)
    if p is None:
        raise not_found("product", sku)
    customers = {c.customer_id: c for c in db.scalars(select(Customer))}
    restricted = commercial_restrictions(ctx, ["sales_orders.total_value_aed"])
    stock = None
    if ctx.has(Permission.INVENTORY_READ):
        stock = next((f for f in inventory.finished_goods_positions(db, ctx) if f.sku == sku), None)
    else:
        restricted.append("stock")
    sos: list[OrderLine] = []
    if ctx.has(Permission.SALES_READ):
        for so in sales.evaluate_orders(db, ctx, as_of=as_of):
            if so.product.id == sku:
                sos.append(OrderLine(id=so.so_id, date=so.order_date, status=so.status,
                                     item=so.customer, quantity=so.quantity, unit=so.unit,
                                     total_value_aed=so.total_value_aed,
                                     due_date=so.requested_delivery,
                                     attention_level=so.attention.level.value))
    else:
        restricted.append("sales_orders")
    mos: list[OrderLine] = []
    if ctx.has(Permission.PRODUCTION_READ):
        for m in db.scalars(select(ProductionOrder).where(ProductionOrder.sku == sku)
                            .order_by(ProductionOrder.mo_id)):
            mos.append(OrderLine(id=m.mo_id, date=m.created_date, status=m.status,
                                 item=Ref(id=m.sales_order_id or "", name=m.sales_order_id or ""),
                                 quantity=m.planned_quantity, unit=m.unit,
                                 due_date=m.target_completion))
    else:
        restricted.append("production_orders")
    return ProductDetail(**_product_out(p, customers), stock=stock, sales_orders=sos,
                         production_orders=mos, restricted_fields=restricted)


# ---- raw materials -----------------------------------------------------------------------

def _material_out(ctx: AuthContext, m: RawMaterial, vendors: dict[str, Vendor],
                  pos: dict[str, inventory.MaterialStockPosition]) -> dict:
    v = vendors.get(m.preferred_vendor_id or "")
    p = pos.get(m.material_id)
    return dict(material_id=m.material_id, name=m.name, category=m.category, unit=m.unit,
                preferred_vendor=Ref(id=v.vendor_id, name=v.name, status=v.status) if v else None,
                unit_cost_aed=commercial(ctx, m.unit_cost_aed), material_reorder_level=m.reorder_level,
                on_hand=p.on_hand if p else None, below_reorder=p.below_reorder if p else None,
                coverage_status=p.coverage_status if p else None, record_source=m.record_source)


def list_raw_materials(db: Session, ctx: AuthContext, *, as_of: date, q: str | None = None,
                       limit: int = 100, offset: int = 0) -> Page[RawMaterialOut]:
    require(db, ctx, Permission.CATALOG_READ, resource="raw_materials")
    stmt = _search(select(RawMaterial), q, RawMaterial.material_id, RawMaterial.name,
                   RawMaterial.category)
    rows, total, limit = _page(db, stmt, [RawMaterial.material_id], limit, offset)
    vendors = {v.vendor_id: v for v in db.scalars(select(Vendor))}
    restricted = commercial_restrictions(ctx, ["unit_cost_aed"])
    pos = {}
    if ctx.has(Permission.INVENTORY_READ):
        pos = {p.material_id: p for p in inventory.material_positions(
            db, ctx, as_of=as_of, material_ids=[m.material_id for m in rows])}
    else:
        restricted += ["on_hand", "below_reorder", "coverage_status"]
    return Page[RawMaterialOut](items=[RawMaterialOut(**_material_out(ctx, m, vendors, pos))
                                       for m in rows], total=total, limit=limit, offset=offset,
                                restricted_fields=restricted)


def get_raw_material(db: Session, ctx: AuthContext, material_id: str, *,
                     as_of: date) -> RawMaterialDetail:
    require(db, ctx, Permission.CATALOG_READ, resource="raw_material")
    m = db.get(RawMaterial, material_id)
    if m is None:
        raise not_found("raw_material", material_id)
    vendors = {v.vendor_id: v for v in db.scalars(select(Vendor))}
    restricted = commercial_restrictions(ctx, ["unit_cost_aed", "purchase_orders.total_value_aed"])
    pos = {}
    if ctx.has(Permission.INVENTORY_READ):
        pos = {p.material_id: p for p in inventory.material_positions(
            db, ctx, as_of=as_of, material_ids=[material_id])}
    else:
        restricted.append("position")
    lines: list[OrderLine] = []
    if ctx.has(Permission.PURCHASE_ORDER_READ):
        for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.material_id == material_id)
                             .order_by(PurchaseOrder.po_date.desc(), PurchaseOrder.po_id.desc())):
            v = vendors.get(po.vendor_id)
            lines.append(OrderLine(id=po.po_id, date=po.po_date, status=po.status,
                                   item=Ref(id=po.vendor_id, name=v.name if v else po.vendor_id),
                                   quantity=po.quantity, unit=po.unit,
                                   total_value_aed=commercial(ctx, po.total_value_aed),
                                   due_date=po.expected_delivery))
    else:
        restricted.append("purchase_orders")
    return RawMaterialDetail(**_material_out(ctx, m, vendors, pos), position=pos.get(material_id),
                             purchase_orders=lines, restricted_fields=restricted)


# ---- employees ---------------------------------------------------------------------------

def _employee_out(ctx: AuthContext, e: Employee, depts: dict[str, str],
                  accounts: dict[str, bool]) -> dict:
    account = None
    if ctx.has(Permission.ADMIN_USERS):
        has = e.employee_id in accounts
        account = EmployeeAccount(has_account=has, account_active=accounts.get(e.employee_id))
    return dict(employee_id=e.employee_id, full_name=e.full_name, department_code=e.department_code,
                department_name=depts.get(e.department_code, e.department_code),
                source_role=e.source_role, app_role=e.app_role, email=e.email, status=e.status,
                record_source=e.record_source, account=account)


def _accounts(db: Session, ctx: AuthContext) -> dict[str, bool]:
    if not ctx.has(Permission.ADMIN_USERS):
        return {}
    # Only two non-secret columns are read: no hash, session or lockout data.
    return dict(db.execute(select(UserAccount.employee_id, UserAccount.is_active)).tuples().all())


def list_employees(db: Session, ctx: AuthContext, *, q: str | None = None,
                   department: str | None = None, limit: int = 100,
                   offset: int = 0) -> Page[EmployeeOut]:
    require(db, ctx, Permission.EMPLOYEE_READ, resource="employees")
    stmt = _search(select(Employee), q, Employee.employee_id, Employee.full_name, Employee.email)
    if department:
        stmt = stmt.where(Employee.department_code == department)
    rows, total, limit = _page(db, stmt, [Employee.employee_id], limit, offset)
    depts = {d.department_code: d.name for d in db.scalars(select(Department))}
    accounts = _accounts(db, ctx)
    return Page[EmployeeOut](items=[EmployeeOut(**_employee_out(ctx, e, depts, accounts))
                                    for e in rows], total=total, limit=limit, offset=offset)


def get_employee(db: Session, ctx: AuthContext, employee_id: str) -> EmployeeDetail:
    require(db, ctx, Permission.EMPLOYEE_READ, resource="employee")
    e = db.get(Employee, employee_id)
    if e is None:
        raise not_found("employee", employee_id)
    depts = {d.department_code: d.name for d in db.scalars(select(Department))}
    approver_for = db.scalars(select(DepartmentApprover.department_code)
                              .where(DepartmentApprover.approver_employee_id == employee_id)
                              .order_by(DepartmentApprover.department_code)).all()
    return EmployeeDetail(**_employee_out(ctx, e, depts, _accounts(db, ctx)),
                          department_approver_for=list(approver_for))
