"""Execution wrapper for every state-changing business command.

One database transaction holds the idempotency record, the state change, its
audit events, notifications and outbox rows: they commit together or not at
all. A refused or failed command is rolled back and then audited in a second,
independent transaction, so denials survive without claiming success.

Idempotency (distinct from the BR06 business duplicate rule):
- a record is bound to the authenticated user, the operation and a hash of the
  validated request;
- the claim is an ``INSERT ... ON CONFLICT DO NOTHING``; PostgreSQL makes a
  concurrent identical insert wait for the first transaction, so a retry that
  arrives while the original is in progress either replays its committed result
  or, if it rolled back, executes afresh;
- only successful outcomes are stored; a refused command may be retried with
  the same key and is evaluated again;
- authorisation is re-checked before any replay.
Command services must not commit; this module owns the transaction.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.permissions import Permission
from app.models import Employee, IdempotencyRecord, UserAccount
from app.services import audit
from app.services.auth import AuthContext

log = logging.getLogger("app.commands")

KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,100}$")
LOCK_TIMEOUT = "15s"
RETRYABLE_SQLSTATES = {"55P03", "40P01", "40001"}  # lock timeout, deadlock, serialisation


@dataclass(frozen=True)
class BusinessTime:
    now: datetime  # timezone-aware instant
    today: date  # business date in the business time zone


class BusinessError(AppError):
    """A refusal produced by a business rule; carries what to audit."""

    def __init__(self, code: str, message: str, *, status_code: int = 409, details: Any = None,
                 audit_action: str | None = None, audit_details: dict[str, Any] | None = None,
                 entity_type: str | None = None, entity_id: str | None = None) -> None:
        super().__init__(message, code=code, status_code=status_code, details=details)
        self.audit_action = audit_action
        self.audit_details = audit_details or {}
        self.entity_type = entity_type
        self.entity_id = entity_id


def check_actor(db: Session, ctx: AuthContext, permission: Permission, *, resource: str,
                human_only: bool = False, lock: bool = False) -> Employee:
    """Re-read the acting account from the database: permission, actor type,
    employee status, account status and current role. Never trusts the request."""

    def deny(code: str, message: str, action: str = "authz.permission_denied") -> BusinessError:
        return BusinessError(code, message, status_code=403, audit_action=action,
                             audit_details={"permission": permission.value, "resource": resource})

    if human_only and ctx.actor_type != "human":
        raise deny("HUMAN_ACTION_REQUIRED", "This action requires a signed-in person",
                   "authz.non_human_actor")
    if not ctx.has(permission):
        raise deny("FORBIDDEN", "You do not have permission to perform this action")
    stmt = (select(Employee, UserAccount)
            .join(UserAccount, UserAccount.employee_id == Employee.employee_id)
            .where(Employee.employee_id == ctx.employee_id)
            .execution_options(populate_existing=True))
    if lock:
        stmt = stmt.with_for_update(read=True)
    row = db.execute(stmt).first()
    if row is None or row[0].status != "Active" or not row[1].is_active:
        raise deny("ACTOR_NOT_ELIGIBLE", "Your account is not eligible to perform this action")
    if row[0].app_role != ctx.role:
        raise deny("ACTOR_NOT_ELIGIBLE", "Your role has changed; sign in again")
    return row[0]


def _canonical(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, dict):
        return {k: _canonical(v) for k, v in sorted(value.items())}
    if isinstance(value, list | tuple):
        return [_canonical(v) for v in value]
    return value


def request_hash(operation: str, payload: BaseModel) -> str:
    body = {"operation": operation, "payload": _canonical(payload.model_dump())}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def _audit_refusal(db: Session, ctx: AuthContext, operation: str, *, outcome: str,
                   action: str | None, entity_type: str | None, entity_id: str | None,
                   details: dict[str, Any]) -> None:
    """Independent transaction, after the command's transaction was rolled back."""
    try:
        audit.record(db, action=action or f"{operation.split(':')[0]}.refused", outcome=outcome,
                     actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                     entity_type=entity_type, entity_id=entity_id,
                     details={"operation": operation, **details})
        db.commit()
    except Exception:  # never hide the original error behind an audit failure
        db.rollback()
        log.exception("refusal_audit_failed")


def _translate_integrity(exc: IntegrityError) -> BusinessError | None:
    """Database backstops expressed as business errors."""
    name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if name == "uq_purchase_requests_open_duplicate":
        return BusinessError("DUPLICATE_SUSPECTED", "An identical request is already open",
                             audit_action="purchase_request.duplicate_prevented",
                             audit_details={"basis": "database_constraint"})
    if name == "uq_purchase_orders_purchase_request_id":
        return BusinessError("PURCHASE_ORDER_EXISTS", "A purchase order already exists")
    if name == "uq_goods_receipts_po_operation_key":
        return BusinessError("RECEIPT_ALREADY_POSTED",
                             "This goods receipt was already posted; it was not posted again",
                             audit_action="goods_receipt.duplicate_prevented",
                             audit_details={"basis": "database_constraint"})
    return None


def _claim(db: Session, ctx: AuthContext, key: str, operation: str, digest: str,
           now: datetime, ttl: timedelta) -> IdempotencyRecord | None:
    """None = this transaction owns the key. Otherwise the stored record to replay."""
    for _ in range(3):
        claimed = db.execute(
            insert(IdempotencyRecord).values(
                user_id=ctx.user_id, idempotency_key=key, endpoint=operation,
                request_hash=digest, state="IN_PROGRESS", created_at=now, expires_at=now + ttl)
            .on_conflict_do_nothing().returning(IdempotencyRecord.idempotency_key)
        ).scalar_one_or_none()
        if claimed is not None:
            return None
        found = db.scalar(select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == ctx.user_id, IdempotencyRecord.idempotency_key == key)
            .with_for_update().execution_options(populate_existing=True))
        if found is None:
            continue
        if found.expires_at <= now:
            db.execute(delete(IdempotencyRecord).where(
                IdempotencyRecord.user_id == ctx.user_id,
                IdempotencyRecord.idempotency_key == key))
            db.expunge(found)
            continue
        if found.endpoint != operation or found.request_hash != digest:
            raise BusinessError("IDEMPOTENCY_KEY_REUSED",
                                "This idempotency key was already used for a different request",
                                audit_action="idempotency.key_reused")
        if found.state != "COMPLETED":
            break
        return found
    raise BusinessError("REQUEST_IN_PROGRESS", "The same request is still being processed; retry")


def run_command[T: BaseModel](
    db: Session, ctx: AuthContext, *, operation: str, key: str | None, payload: BaseModel,
    result_type: type[T], authorize: Callable[[], None], execute: Callable[[], T],
    time: BusinessTime, ttl_hours: int, entity_type: str | None = None,
    entity_id: str | None = None,
) -> tuple[T, bool]:
    """Returns (result, replayed)."""
    if key is None or not KEY_PATTERN.match(key):
        raise AppError("An Idempotency-Key header (8-100 characters: letters, digits, . _ : -) "
                       "is required", code="IDEMPOTENCY_KEY_REQUIRED", status_code=422)
    digest = request_hash(operation, payload)
    db.commit()  # close the read-only transaction opened by authentication
    db.expire_all()

    def refuse(exc: BusinessError) -> None:
        db.rollback()
        _audit_refusal(db, ctx, operation,
                       outcome="denied" if exc.status_code in (403, 404, 409) else "failed",
                       action=exc.audit_action, entity_type=exc.entity_type or entity_type,
                       entity_id=exc.entity_id or entity_id,
                       details={"code": exc.code, **exc.audit_details})

    def crash(exc: BaseException) -> None:
        db.rollback()
        _audit_refusal(db, ctx, operation, outcome="failed", action="transaction.failed",
                       entity_type=entity_type, entity_id=entity_id,
                       details={"code": "INTERNAL_ERROR", "error_type": type(exc).__name__})

    try:
        authorize()
        db.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
        stored = _claim(db, ctx, key, operation, digest, time.now, timedelta(hours=ttl_hours))
        if stored is not None:
            body = stored.response_body or {}
            db.rollback()
            return result_type.model_validate(body), True
        result = execute()
        record = db.get(IdempotencyRecord, (ctx.user_id, key), populate_existing=True)
        assert record is not None
        record.state, record.response_status = "COMPLETED", 200
        record.response_body = result.model_dump(mode="json")
        db.flush()
    except BusinessError as exc:
        refuse(exc)
        raise
    except IntegrityError as exc:
        translated = _translate_integrity(exc)
        if translated is None:
            crash(exc)
            raise
        refuse(translated)
        raise translated from exc
    except OperationalError as exc:
        if getattr(exc.orig, "sqlstate", None) not in RETRYABLE_SQLSTATES:
            crash(exc)
            raise
        busy = BusinessError("CONCURRENT_MODIFICATION",
                             "Another change is in progress on this record; retry")
        refuse(busy)
        raise busy from exc
    except AppError as exc:  # e.g. not found
        refuse(BusinessError(exc.code, exc.message, status_code=exc.status_code))
        raise
    except Exception as exc:
        crash(exc)
        raise

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        # A commit error can be ambiguous: only report failure if it did not commit.
        done = db.scalar(select(IdempotencyRecord.state).where(
            IdempotencyRecord.user_id == ctx.user_id, IdempotencyRecord.idempotency_key == key))
        if done != "COMPLETED":
            crash(exc)
            raise
    return result, False
