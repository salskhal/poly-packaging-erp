"""State-changing business endpoints (plus notifications and the audit viewer).

Routers are thin. Authentication and CSRF are enforced by ``CurrentUser``, the
Origin guard by middleware, and every business rule by the services. Each
command needs an ``Idempotency-Key`` header; a replayed response carries
``Idempotent-Replay: true``.
"""

from __future__ import annotations

from datetime import UTC
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Response

from app.api.deps import AppClock, AppSettings, CurrentUser, DbSession
from app.core.clock import business_today
from app.schemas.common import MAX_PAGE, Ref
from app.schemas.workflow import (
    AuditPage,
    CancelInput,
    DecisionInput,
    DecisionResult,
    HoldCommandResult,
    HoldReviewInput,
    NotificationList,
    NotificationOut,
    PurchaseRequestInput,
    PurchaseRequestPreview,
    PurchaseRequestResult,
    ReceiptInput,
    ReceiptResult,
    ReleaseInput,
)
from app.services import approvals, audit_view, holds, notifications, purchasing, receiving
from app.services.commands import BusinessTime

router = APIRouter(prefix="/api")


def get_business_time(clock: AppClock, settings: AppSettings) -> BusinessTime:
    return BusinessTime(now=clock.now().astimezone(UTC),
                        today=business_today(clock, settings.tz))


Time = Annotated[BusinessTime, Depends(get_business_time)]
Key = Annotated[str | None, Header(alias="Idempotency-Key")]
RowId = Annotated[int, Path(ge=1, le=2**62)]
RecordId = Annotated[str, Path(min_length=1, max_length=40)]


def _replay(response: Response, outcome: tuple):  # type: ignore[type-arg,no-untyped-def]
    result, replayed = outcome
    if replayed:
        response.headers["Idempotent-Replay"] = "true"
    return result


@router.post("/purchase-requests/preview", response_model=PurchaseRequestPreview,
             tags=["workflow"])
def preview_purchase_request(data: PurchaseRequestInput, user: CurrentUser, db: DbSession,
                             time: Time, settings: AppSettings) -> PurchaseRequestPreview:
    return purchasing.preview(db, user, data, time=time, tz=settings.tz)


@router.post("/purchase-requests", response_model=PurchaseRequestResult, tags=["workflow"])
def create_purchase_request(data: PurchaseRequestInput, user: CurrentUser, db: DbSession,
                            time: Time, settings: AppSettings, response: Response,
                            key: Key = None) -> PurchaseRequestResult:
    return _replay(response, purchasing.submit(
        db, user, data, key=key, time=time, tz=settings.tz,
        ttl_hours=settings.idempotency_ttl_hours, channel="web"))


@router.post("/purchase-requests/{pr_id}/cancel", response_model=PurchaseRequestResult,
             tags=["workflow"])
def cancel_purchase_request(pr_id: RecordId, data: CancelInput, user: CurrentUser, db: DbSession,
                            time: Time, settings: AppSettings, response: Response,
                            key: Key = None) -> PurchaseRequestResult:
    return _replay(response, purchasing.cancel(
        db, user, pr_id, data, key=key, time=time, ttl_hours=settings.idempotency_ttl_hours))


@router.post("/approvals/{step_id}/decision", response_model=DecisionResult, tags=["workflow"])
def decide(step_id: RowId, data: DecisionInput, user: CurrentUser, db: DbSession, time: Time,
           settings: AppSettings, response: Response, key: Key = None) -> DecisionResult:
    return _replay(response, approvals.decide(
        db, user, step_id, data, key=key, time=time, ttl_hours=settings.idempotency_ttl_hours))


@router.post("/purchase-orders/{po_id}/receipts", response_model=ReceiptResult, tags=["workflow"])
def post_receipt(po_id: RecordId, data: ReceiptInput, user: CurrentUser, db: DbSession, time: Time,
                 settings: AppSettings, response: Response, key: Key = None) -> ReceiptResult:
    return _replay(response, receiving.post_receipt(
        db, user, po_id, data, key=key, time=time, ttl_hours=settings.idempotency_ttl_hours,
        receiving_departments=settings.receiving_department_set))


@router.post("/sales-orders/{so_id}/hold-review", response_model=HoldCommandResult,
             tags=["workflow"])
def review_hold(so_id: RecordId, data: HoldReviewInput, user: CurrentUser, db: DbSession, time: Time,
                settings: AppSettings, response: Response, key: Key = None) -> HoldCommandResult:
    return _replay(response, holds.review(
        db, user, so_id, data, key=key, time=time, ttl_hours=settings.idempotency_ttl_hours))


@router.post("/sales-orders/{so_id}/release", response_model=HoldCommandResult, tags=["workflow"])
def release_order(so_id: RecordId, data: ReleaseInput, user: CurrentUser, db: DbSession, time: Time,
                  settings: AppSettings, response: Response,
                  key: Key = None) -> HoldCommandResult:
    return _replay(response, holds.release(
        db, user, so_id, data, key=key, time=time, ttl_hours=settings.idempotency_ttl_hours))


@router.get("/resolve/{kind}", response_model=list[Ref], tags=["workflow"])
def resolve(kind: Literal["material", "vendor"], user: CurrentUser, db: DbSession,
            q: Annotated[str, Query(max_length=100)]) -> list[Ref]:
    return purchasing.resolve(db, user, kind, q)


@router.get("/notifications", response_model=NotificationList, tags=["notifications"])
def list_notifications(user: CurrentUser, db: DbSession, unread_only: bool = False,
                       limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 100,
                       offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0) -> NotificationList:
    return notifications.list_notifications(db, user, unread_only=unread_only, limit=limit,
                                            offset=offset)


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut,
             tags=["notifications"])
def read_notification(notification_id: RowId, user: CurrentUser, db: DbSession,
                      time: Time) -> NotificationOut:
    return notifications.mark_read(db, user, notification_id, time=time)


@router.get("/audit", response_model=AuditPage, tags=["audit"])
def audit_events(user: CurrentUser, db: DbSession,
                 entity_type: Annotated[str | None, Query(max_length=40)] = None,
                 entity_id: Annotated[str | None, Query(max_length=64)] = None,
                 action: Annotated[str | None, Query(max_length=80)] = None,
                 outcome: Literal["success", "denied", "failed"] | None = None,
                 actor_id: Annotated[str | None, Query(max_length=20)] = None,
                 limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
                 offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0) -> AuditPage:
    return audit_view.list_events(db, user, entity_type=entity_type, entity_id=entity_id,
                                  action=action, outcome=outcome, actor_id=actor_id,
                                  limit=limit, offset=offset)
