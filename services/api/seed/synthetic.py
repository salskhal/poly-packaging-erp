"""Clearly separated synthetic supplements (decision D2).

Everything here is fictional prototype data labelled record_source =
'synthetic_supplement' (or 'derived_from_source' where it restates a workbook
fact). Like the importer it is insert-if-missing and never overwrites rows.
Requires the workbook import to have run first (employees, customers).
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.security import MIN_PASSWORD_LENGTH, hash_password
from app.models import (
    AuditEvent,
    CustomerInvoice,
    Department,
    DepartmentApprover,
    Document,
    DocumentChunk,
    Employee,
    UserAccount,
)
from seed.importer import IMPORT_LOCK_KEY, ImportReport, department_code, upsert

SEED_DIR = Path(__file__).resolve().parent
SYN = "synthetic_supplement"
# Values that must never be accepted as the demo password (placeholders / previously
# published examples).
REJECTED_DEMO_PASSWORDS = {"Demo-Only-Passw0rd!", "change-me", "password", "changeme"}


class SyntheticSeedError(Exception):
    pass


def _load_json(name: str) -> dict[str, Any]:
    return json.loads((SEED_DIR / "synthetic" / name).read_text(encoding="utf-8"))


def seed_approval_routing(session: Session, report: ImportReport) -> None:
    cfg = _load_json("approval_routing.json")
    if cfg.get("senior_approver") is not None:
        raise SyntheticSeedError("the default dataset must not configure a senior approver")
    for row in cfg["department_approvers"]:
        code = department_code(row["department"])
        if session.get(Department, code) is None:
            raise SyntheticSeedError(f"unknown department {row['department']!r}")
        approver = session.get(Employee, row["approver_employee_id"])
        if approver is None or approver.status != "Active" or approver.app_role != "MANAGER":
            raise SyntheticSeedError(
                f"department approver {row['approver_employee_id']} must be an active MANAGER")
        upsert(session, DepartmentApprover, {"department_code": code}, {
            "approver_employee_id": row["approver_employee_id"], "basis": row["basis"],
            "record_source": row["record_source"]}, report)
    session.flush()


def seed_demo_accounts(session: Session, report: ImportReport, demo_password: str) -> None:
    """One development-only login per source employee. Existing accounts (and
    their passwords) are left untouched."""
    for emp in session.scalars(select(Employee).where(Employee.record_source == "source_workbook")
                               .order_by(Employee.employee_id)):
        existing = session.scalar(select(UserAccount).where(
            UserAccount.employee_id == emp.employee_id))
        if existing is not None:
            report.unchanged["user_accounts"] += 1
            continue
        # A fresh salted Argon2id hash per account (never shared between accounts).
        session.add(UserAccount(employee_id=emp.employee_id, username=emp.email.lower(),
                                password_hash=hash_password(demo_password), is_active=True,
                                record_source=SYN))
        report.inserted["user_accounts"] += 1
    session.flush()


def seed_invoices(session: Session, report: ImportReport) -> None:
    for inv in _load_json("customer_invoices.json")["invoices"]:
        amount, paid = Decimal(inv["amount_aed"]), Decimal(inv["amount_paid_aed"])
        expected = "Paid" if paid == amount else ("Partially Paid" if paid > 0 else "Open")
        if inv["status"] != expected:
            raise SyntheticSeedError(f"{inv['invoice_id']}: status {inv['status']!r} inconsistent "
                                     f"with amounts (expected {expected!r})")
        upsert(session, CustomerInvoice, {"invoice_id": inv["invoice_id"]}, {
            "customer_id": inv["customer_id"], "sales_order_id": inv.get("sales_order_id"),
            "issue_date": date.fromisoformat(inv["issue_date"]),
            "due_date": date.fromisoformat(inv["due_date"]), "amount_aed": amount,
            "amount_paid_aed": paid, "status": inv["status"],
            "notes": "Synthetic receivable (prototype supplement)", "record_source": SYN}, report)
    session.flush()


def parse_markdown_document(path: Path) -> tuple[dict[str, str], list[tuple[str, str]]]:
    raw = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not raw.startswith("---\n"):
        raise SyntheticSeedError(f"{path.name}: missing front matter")
    _, fm, body = raw.split("---\n", 2)
    meta = dict(line.split(":", 1) for line in fm.strip().splitlines())
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    chunks: list[tuple[str, str]] = []
    heading, lines = meta.get("title", path.stem), []
    for line in body.splitlines():
        if line.startswith("# "):
            heading = line[2:].strip()
            continue
        if line.startswith("## "):
            if "".join(lines).strip():
                chunks.append((heading, "\n".join(lines).strip()))
            heading, lines = line[3:].strip(), []
            continue
        lines.append(line)
    if "".join(lines).strip():
        chunks.append((heading, "\n".join(lines).strip()))
    return meta, chunks


def seed_documents(session: Session, report: ImportReport) -> None:
    for path in sorted((SEED_DIR / "documents").glob("*.md")):
        meta, chunks = parse_markdown_document(path)
        digest = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        doc = session.get(Document, meta["doc_id"])
        if doc is not None:
            if doc.content_sha256 != digest:
                report.preserved["documents"].append(f"{meta['doc_id']}: content differs")
            else:
                report.unchanged["documents"] += 1
            continue
        session.add(Document(
            doc_id=meta["doc_id"], title=meta["title"], doc_type=meta["doc_type"],
            classification=meta["classification"], source_path=f"seed/documents/{path.name}",
            content_sha256=digest, effective_date=date.fromisoformat(meta["effective_date"]),
            record_source=SYN))
        session.flush()
        for i, (heading, body) in enumerate(chunks):
            session.add(DocumentChunk(doc_id=meta["doc_id"], chunk_index=i, heading=heading,
                                      body=body))
        report.inserted["documents"] += 1
        report.inserted["document_chunks"] += len(chunks)
    session.flush()


def validate_sample_emails() -> int:
    """Sample emails stay as files (read by the future simulated mailbox adapter)."""
    n = 0
    for path in sorted((SEED_DIR / "sample_emails").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        missing = {"message_id", "from", "subject", "body", "_provenance"} - data.keys()
        if missing:
            raise SyntheticSeedError(f"{path.name}: missing {sorted(missing)}")
        n += 1
    return n


def validate_demo_password(demo_password: str | None) -> str:
    if not demo_password:
        raise SyntheticSeedError("DEMO_USER_PASSWORD is not set (see .env.example)")
    if len(demo_password) < MIN_PASSWORD_LENGTH:
        raise SyntheticSeedError(f"DEMO_USER_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters")
    if demo_password in REJECTED_DEMO_PASSWORDS:
        raise SyntheticSeedError("DEMO_USER_PASSWORD uses a known placeholder value; choose your own")
    return demo_password


def rotate_demo_passwords(session: Session, *, demo_password: str | None, app_env: str) -> int:
    """Explicit, development-only: re-hash the password of every SYNTHETIC demo account
    and revoke their sessions. Never touches application-created accounts."""
    if app_env == "production":
        raise SyntheticSeedError("refusing to rotate demo passwords with APP_ENV=production")
    password = validate_demo_password(demo_password)
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": IMPORT_LOCK_KEY})
    accounts = session.scalars(select(UserAccount).where(UserAccount.record_source == SYN)).all()
    for acc in accounts:
        acc.password_hash = hash_password(password)
        acc.failed_login_count, acc.locked_until, acc.last_failed_login_at = 0, None, None
    session.execute(text(
        "UPDATE user_sessions SET revoked_at = now(), revoked_reason = 'demo_password_rotated' "
        "WHERE revoked_at IS NULL AND user_id IN (SELECT user_id FROM user_accounts "
        "WHERE record_source = :s)"), {"s": SYN})
    session.add(AuditEvent(actor_type="system", action="data.demo_passwords_rotated",
                           outcome="success", details={"accounts": len(accounts)}))
    session.flush()
    return len(accounts)


def seed_synthetic(session: Session, *, demo_password: str | None, app_env: str) -> ImportReport:
    """Runs inside the caller's transaction."""
    if app_env == "production":
        raise SyntheticSeedError("refusing to create demo accounts with APP_ENV=production")
    validate_demo_password(demo_password)
    report = ImportReport()
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": IMPORT_LOCK_KEY})
    if session.scalar(select(Employee.employee_id).limit(1)) is None:
        raise SyntheticSeedError("no employees found: run the workbook import first")
    seed_approval_routing(session, report)
    seed_demo_accounts(session, report, demo_password)
    seed_invoices(session, report)
    seed_documents(session, report)
    report.source_counts["sample_email_files"] = validate_sample_emails()
    session.add(AuditEvent(actor_type="system", action="data.synthetic_seed", outcome="success",
                           details={"inserted": dict(report.inserted)}))
    session.flush()
    return report
