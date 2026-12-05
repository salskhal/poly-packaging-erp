"""Receivables (Finance only, ``finance:read``; TS06, decision D5).

The workbook has no invoice or payment data; ``customer_invoices`` holds a
labelled synthetic supplement (decision D2). Every response carries that
provenance so it is never mistaken for source data.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.models import Customer, CustomerInvoice
from app.schemas.common import MAX_PAGE, Page, Ref
from app.schemas.finance import (
    AgingBucket,
    CustomerReceivable,
    InvoiceOut,
    Provenance,
    ReceivablesReport,
    ReceivablesTotals,
)
from app.services.access import not_found, require
from app.services.auth import AuthContext

ZERO = Decimal("0.00")  # money: two decimals even for empty sums
BUCKETS = ("Not yet due", "1-30 days", "31-60 days", "61-90 days", "Over 90 days")
SYNTHETIC_DISCLOSURE = (
    "Supplemental demonstration data: the source workbook contains no invoices or payments. "
    "These receivables are a labelled synthetic supplement (record_source = "
    "'synthetic_supplement', decision D2) created for the prototype.")


def _bucket(days_overdue: int) -> str:
    if days_overdue <= 0:
        return BUCKETS[0]
    if days_overdue <= 30:
        return BUCKETS[1]
    if days_overdue <= 60:
        return BUCKETS[2]
    if days_overdue <= 90:
        return BUCKETS[3]
    return BUCKETS[4]


def outstanding(inv: CustomerInvoice) -> Decimal:
    return ZERO if inv.status == "Void" else max(inv.amount_aed - inv.amount_paid_aed, ZERO)


def _invoice_out(inv: CustomerInvoice, customers: dict[str, Customer], as_of: date) -> InvoiceOut:
    out = outstanding(inv)
    days = max((as_of - inv.due_date).days, 0) if out > ZERO else 0
    c = customers.get(inv.customer_id)
    return InvoiceOut(
        invoice_id=inv.invoice_id,
        customer=Ref(id=inv.customer_id, name=c.name if c else inv.customer_id,
                     status=c.status if c else None),
        sales_order_id=inv.sales_order_id, issue_date=inv.issue_date, due_date=inv.due_date,
        amount_aed=inv.amount_aed, amount_paid_aed=inv.amount_paid_aed, outstanding_aed=out,
        status=inv.status, days_overdue=days, aging_bucket=_bucket(days),
        record_source=inv.record_source, synthetic=inv.record_source == "synthetic_supplement",
        notes=inv.notes)


def _provenance(sources: set[str]) -> Provenance:
    synthetic = "synthetic_supplement" in sources
    return Provenance(record_sources=sorted(sources), synthetic=synthetic,
                      disclosure=SYNTHETIC_DISCLOSURE if synthetic else
                      "Receivables recorded by the application.")


def list_invoices(db: Session, ctx: AuthContext, *, as_of: date, customer_id: str | None = None,
                  status: str | None = None, outstanding_only: bool = False, limit: int = 100,
                  offset: int = 0) -> Page[InvoiceOut]:
    require(db, ctx, Permission.FINANCE_READ, resource="finance.invoices")
    stmt = select(CustomerInvoice)
    if customer_id:
        stmt = stmt.where(CustomerInvoice.customer_id == customer_id)
    if status:
        stmt = stmt.where(CustomerInvoice.status == status)
    if outstanding_only:
        stmt = stmt.where(CustomerInvoice.status != "Void",
                          CustomerInvoice.amount_aed > CustomerInvoice.amount_paid_aed)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    limit = min(limit, MAX_PAGE)
    customers = {c.customer_id: c for c in db.scalars(select(Customer))}
    rows = db.scalars(stmt.order_by(CustomerInvoice.due_date, CustomerInvoice.invoice_id)
                      .limit(limit).offset(offset)).all()
    return Page[InvoiceOut](items=[_invoice_out(i, customers, as_of) for i in rows], total=total,
                            limit=limit, offset=offset)


def get_invoice(db: Session, ctx: AuthContext, invoice_id: str, *, as_of: date) -> InvoiceOut:
    require(db, ctx, Permission.FINANCE_READ, resource="finance.invoice")
    inv = db.get(CustomerInvoice, invoice_id)
    if inv is None:
        raise not_found("invoice", invoice_id)
    customers = {c.customer_id: c for c in db.scalars(select(Customer))}
    return _invoice_out(inv, customers, as_of)


def receivables_report(db: Session, ctx: AuthContext, *, as_of: date,
                       customer_id: str | None = None) -> ReceivablesReport:
    require(db, ctx, Permission.FINANCE_READ, resource="finance.receivables")
    customers = {c.customer_id: c for c in db.scalars(select(Customer))}
    stmt = select(CustomerInvoice).order_by(CustomerInvoice.due_date, CustomerInvoice.invoice_id)
    if customer_id:
        stmt = stmt.where(CustomerInvoice.customer_id == customer_id)
    all_rows = db.scalars(stmt).all()
    invoices = [_invoice_out(i, customers, as_of) for i in all_rows]
    open_inv = [i for i in invoices if i.outstanding_aed > ZERO]
    aging = [AgingBucket(bucket=b, invoice_count=sum(1 for i in open_inv if i.aging_bucket == b),
                         outstanding_aed=sum((i.outstanding_aed for i in open_inv
                                              if i.aging_bucket == b), ZERO)) for b in BUCKETS]
    per_customer: dict[str, list[InvoiceOut]] = {}
    for i in open_inv:
        per_customer.setdefault(i.customer.id, []).append(i)
    rows = []
    for cid, invs in per_customer.items():
        c = customers.get(cid)
        rows.append(CustomerReceivable(
            customer=invs[0].customer, payment_terms=c.payment_terms if c else None,
            open_invoice_count=len(invs), outstanding_aed=sum((i.outstanding_aed for i in invs), ZERO),
            overdue_aed=sum((i.outstanding_aed for i in invs if i.days_overdue > 0), ZERO),
            oldest_due_date=min(i.due_date for i in invs),
            max_days_overdue=max(i.days_overdue for i in invs)))
    rows.sort(key=lambda r: (-r.outstanding_aed, r.customer.id))
    total = sum((i.outstanding_aed for i in open_inv), ZERO)
    overdue = sum((i.outstanding_aed for i in open_inv if i.days_overdue > 0), ZERO)
    return ReceivablesReport(
        as_of=as_of, currency="AED",
        definition="Outstanding = invoice amount minus amount paid, for invoices that are not "
                   "Void. Overdue = outstanding and the due date is before the business date "
                   "(Asia/Dubai).",
        provenance=_provenance({r.record_source for r in all_rows} or {"synthetic_supplement"}),
        totals=ReceivablesTotals(outstanding_aed=total, overdue_aed=overdue,
                                 not_yet_due_aed=total - overdue, open_invoice_count=len(open_inv),
                                 customers_with_outstanding=len(rows)),
        aging=aging, customers=rows, invoices=open_inv)
