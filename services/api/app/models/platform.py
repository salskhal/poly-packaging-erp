"""Cross-cutting platform tables: documents + full-text chunks, notifications,
outbound (simulated) messages, audit events and idempotency records."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, RecordSourceMixin, in_values, record_source_check

DOC_CLASSIFICATIONS = ("INTERNAL", "FINANCE_RESTRICTED")
OUTBOUND_CHANNELS = ("EMAIL", "TEAMS")
OUTBOUND_STATUSES = ("PENDING", "SIMULATED_SENT", "FAILED")
AUDIT_ACTOR_TYPES = ("human", "agent_tool", "system")
AUDIT_OUTCOMES = ("success", "denied", "failed")
IDEMPOTENCY_STATES = ("IN_PROGRESS", "COMPLETED")


class Document(RecordSourceMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(in_values("classification", DOC_CLASSIFICATIONS), name="classification"),
        record_source_check(),
    )

    doc_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(40), nullable=False)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    source_path: Mapped[str | None] = mapped_column(String(300))
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("doc_id", "chunk_index", name="uq_document_chunks_doc_chunk"),
        CheckConstraint("chunk_index >= 0", name="chunk_index_nonneg"),
        Index("ix_document_chunks_tsv", "tsv", postgresql_using="gin"),
    )

    chunk_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    doc_id: Mapped[str] = mapped_column(
        ForeignKey("documents.doc_id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    heading: Mapped[str | None] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', coalesce(heading, '') || ' ' || body)", persisted=True),
    )


class Notification(Base):
    __tablename__ = "notifications"

    notification_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    recipient_employee_id: Mapped[str] = mapped_column(
        ForeignKey("employees.employee_id"), nullable=False
    )
    notification_type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_notifications_recipient_unread", "recipient_employee_id", "read_at"),
    )


class OutboundMessage(Base):
    """Outbox for simulated Microsoft Teams / email delivery (never sent externally)."""

    __tablename__ = "outbound_messages"
    __table_args__ = (
        CheckConstraint(in_values("channel", OUTBOUND_CHANNELS), name="channel"),
        CheckConstraint(in_values("status", OUTBOUND_STATUSES), name="status"),
        CheckConstraint("attempts >= 0", name="attempts_nonneg"),
        Index("ix_outbound_messages_status_next", "status", "next_attempt_at"),
    )

    message_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    recipient: Mapped[str] = mapped_column(String(254), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(300))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40))
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    """Append-only audit trail. The runtime DB role is granted INSERT/SELECT only
    (enforced by migration grants and verified by tests)."""

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(in_values("actor_type", AUDIT_ACTOR_TYPES), name="actor_type"),
        CheckConstraint(in_values("outcome", AUDIT_OUTCOMES), name="outcome"),
        Index("ix_audit_events_entity", "entity_type", "entity_id"),
        Index("ix_audit_events_occurred_at", "occurred_at"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    actor_employee_id: Mapped[str | None] = mapped_column(
        ForeignKey("employees.employee_id"), index=True
    )
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    on_behalf_of_employee_id: Mapped[str | None] = mapped_column(
        ForeignKey("employees.employee_id"), index=True
    )
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (
        CheckConstraint(in_values("state", IDEMPOTENCY_STATES), name="state"),
        CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_accounts.user_id"), primary_key=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(200), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    response_status: Mapped[int | None] = mapped_column(Integer)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
