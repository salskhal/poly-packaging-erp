"""In-app notifications plus a clearly SIMULATED email / Teams outbox.

Rows are written inside the originating business transaction. Nothing is ever
transmitted: there is no delivery worker and no Microsoft connection. Texts
never contain prices, values or balances, so they cannot leak restricted data.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.logging import correlation_id_var
from app.models import Employee, Notification, OutboundMessage, UserAccount
from app.schemas.common import MAX_PAGE
from app.schemas.workflow import NotificationList, NotificationOut, OutboxMessageOut
from app.services.access import not_found, out_of_scope
from app.services.auth import AuthContext
from app.services.commands import BusinessTime

SIMULATION_NOTICE = ("SIMULATED: no email or Teams message is sent. This prototype is not "
                     "connected to Microsoft Graph, Outlook, Teams or Power Automate.")


def notify(db: Session, recipients: Iterable[str | None], *, kind: str, title: str, body: str,
           entity_type: str, entity_id: str, time: BusinessTime) -> None:
    ids = sorted({r for r in recipients if r})
    if not ids:
        return
    for emp in db.scalars(select(Employee).where(Employee.employee_id.in_(ids),
                                                 Employee.status == "Active")):
        db.add(Notification(recipient_employee_id=emp.employee_id, notification_type=kind,
                            title=title[:200], body=body, entity_type=entity_type,
                            entity_id=entity_id, created_at=time.now))
        for channel in ("EMAIL", "TEAMS"):
            db.add(OutboundMessage(
                channel=channel, recipient=emp.email, subject=f"[SIMULATED] {title}"[:300],
                payload={"simulated": True, "notice": SIMULATION_NOTICE, "body": body,
                         "notification_type": kind},
                status="SIMULATED_SENT", sent_at=time.now, entity_type=entity_type,
                entity_id=entity_id, correlation_id=correlation_id_var.get(), created_at=time.now))


def administrators(db: Session) -> list[str]:
    return list(db.scalars(
        select(Employee.employee_id)
        .join(UserAccount, UserAccount.employee_id == Employee.employee_id)
        .where(Employee.app_role == "ADMIN", Employee.status == "Active",
               UserAccount.is_active)))


def _out(n: Notification) -> NotificationOut:
    return NotificationOut(
        notification_id=n.notification_id, notification_type=n.notification_type, title=n.title,
        body=n.body, entity_type=n.entity_type, entity_id=n.entity_id, created_at=n.created_at,
        read_at=n.read_at)


def list_notifications(db: Session, ctx: AuthContext, *, unread_only: bool = False,
                       limit: int = 100, offset: int = 0) -> NotificationList:
    """Only ever the caller's own notifications and simulated messages."""
    mine = Notification.recipient_employee_id == ctx.employee_id
    stmt = select(Notification).where(mine)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    unread = db.scalar(select(func.count()).select_from(Notification)
                       .where(mine, Notification.read_at.is_(None))) or 0
    rows = db.scalars(stmt.order_by(Notification.notification_id.desc())
                      .limit(min(limit, MAX_PAGE)).offset(offset))
    outbox = db.scalars(select(OutboundMessage)
                        .where(OutboundMessage.recipient == ctx.email)
                        .order_by(OutboundMessage.message_id.desc()).limit(20))
    return NotificationList(
        items=[_out(n) for n in rows], total=total, unread=unread,
        simulated_outbox=[OutboxMessageOut(
            message_id=m.message_id, channel=m.channel, subject=m.subject, status=m.status,
            entity_type=m.entity_type, entity_id=m.entity_id, created_at=m.created_at)
            for m in outbox],
        integration_notice=SIMULATION_NOTICE)


def mark_read(db: Session, ctx: AuthContext, notification_id: int, *,
              time: BusinessTime) -> NotificationOut:
    """Idempotent by nature: the first read time is kept."""
    n = db.get(Notification, notification_id)
    if n is None:
        raise not_found("notification", str(notification_id))
    if n.recipient_employee_id != ctx.employee_id:
        raise out_of_scope(db, ctx, entity_type="notification", entity_id=str(notification_id))
    if n.read_at is None:
        n.read_at = time.now
        db.commit()
    return _out(n)
