"""Server-side conversation store, draft lifecycle, ownership isolation, and checkpointing.

Uses LangGraph's ``InMemorySaver`` for conversation checkpointing (initial M4 design).
State is lost if the API restarts; committed financial transactions in PostgreSQL are
completely independent of volatile conversation memory.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from langgraph.checkpoint.memory import InMemorySaver

from app.core.permissions import Permission
from app.schemas.assistant import (
    AssistantMessageOut,
    DraftStatus,
    PurchaseRequestDraftOut,
)
from app.schemas.workflow import PurchaseRequestInput, PurchaseRequestPreview, PurchaseRequestResult
from app.services.auth import AuthContext

PERSISTENCE_NOTICE = (
    "Conversation history and unconfirmed drafts are stored in server memory (InMemorySaver) "
    "and may be lost if the API restarts. Committed purchase requests and audit logs are "
    "persisted in PostgreSQL."
)
REDACTED_MESSAGE = (
    "[Message content redacted because your current role permissions no longer include "
    "access to the restricted data shown in this turn.]"
)


def draft_fingerprint(preview: PurchaseRequestPreview, payload: PurchaseRequestInput) -> str:
    """Canonical SHA-256 fingerprint of every material financial and routing fact in a draft.

    If material unit cost, total value, vendor status, or required approval routing changes
    between preview and confirmation, the fingerprint changes and stale confirmation is rejected.
    """
    canonical = {
        "material_id": preview.material.id if preview.material else payload.material_id,
        "material_name": preview.material.name if preview.material else "",
        "vendor_id": preview.vendor.id if preview.vendor else payload.vendor_id,
        "vendor_name": preview.vendor.name if preview.vendor else "",
        "vendor_status": preview.vendor.status if preview.vendor else None,
        "quantity": format(payload.quantity.normalize(), "f"),
        "unit": preview.unit.upper(),
        "priority": payload.priority,
        "unit_cost_aed": str(preview.unit_cost_aed) if preview.unit_cost_aed is not None else None,
        "total_value_aed": str(preview.total_value_aed) if preview.total_value_aed is not None else None,
        "would_be_blocked": preview.would_be_blocked,
        "approval_stages": [
            {
                "sequence": s.sequence,
                "level": s.approval_level,
                "approver_id": s.approver.id if s.approver else None,
                "blocked_reason": s.blocked_reason,
            }
            for s in preview.approval_stages
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass
class StoredMessage:
    message: AssistantMessageOut
    required_permissions: frozenset[Permission] = field(default_factory=frozenset)


@dataclass
class PendingDraft:
    draft_id: str
    conversation_id: str
    owner_user_id: uuid.UUID
    owner_employee_id: str
    source_channel: Literal["chat", "email"]
    canonical_input: PurchaseRequestInput
    preview: PurchaseRequestPreview
    fingerprint: str
    vendor_source: str | None
    disclosures: list[str]
    created_at: datetime
    expires_at: datetime
    status: DraftStatus = "pending_confirmation"
    submitted_result: PurchaseRequestResult | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def idempotency_key(self) -> str:
        return f"draft-{self.draft_id}"

    def is_expired(self, now: datetime) -> bool:
        return now >= self.expires_at

    def to_out(self, now: datetime) -> PurchaseRequestDraftOut:
        effective_status: DraftStatus = self.status
        if effective_status == "pending_confirmation" and self.is_expired(now):
            effective_status = "expired"
        assert self.preview.material is not None and self.preview.vendor is not None
        return PurchaseRequestDraftOut(
            draft_id=self.draft_id,
            conversation_id=self.conversation_id,
            status=effective_status,
            created_at=self.created_at,
            expires_at=self.expires_at,
            source_channel=self.source_channel,
            material=self.preview.material,
            vendor=self.preview.vendor,
            vendor_source=self.vendor_source,
            quantity=self.canonical_input.quantity,
            unit=self.preview.unit,
            priority=self.canonical_input.priority,
            notes=self.canonical_input.notes,
            unit_cost_aed=self.preview.unit_cost_aed,
            total_value_aed=self.preview.total_value_aed,
            availability=self.preview.availability,
            approval_stages=self.preview.approval_stages,
            would_be_blocked=self.preview.would_be_blocked,
            warnings=self.preview.warnings,
            issues=self.preview.issues,
            duplicate=self.preview.duplicate,
            can_confirm=(effective_status == "pending_confirmation" and self.preview.can_submit),
            disclosures=list(self.disclosures),
            submitted_pr_id=self.submitted_result.pr_id if self.submitted_result else None,
            submitted_status=self.submitted_result.status if self.submitted_result else None,
        )


@dataclass
class ConversationRecord:
    conversation_id: str
    thread_id: str
    owner_user_id: uuid.UUID
    owner_employee_id: str
    owner_role_at_creation: str
    last_role: str
    created_at: datetime
    updated_at: datetime
    messages: list[StoredMessage] = field(default_factory=list)
    drafts: dict[str, PendingDraft] = field(default_factory=dict)
    active_draft_id: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


MAX_CONVERSATIONS_GLOBAL = 200
MAX_CONVERSATIONS_PER_USER = 20
MAX_MESSAGES_PER_CONVERSATION = 60


class AssistantStore:
    """Bounded in-memory conversation & draft registry paired with a LangGraph InMemorySaver."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conversations: dict[str, ConversationRecord] = {}
        self.checkpointer = InMemorySaver()

    def clear(self) -> None:
        with self._lock:
            self._conversations.clear()
            self.checkpointer = InMemorySaver()

    def _evict_if_needed_locked(self, user_id: uuid.UUID) -> None:
        user_convs = [
            c for c in self._conversations.values() if c.owner_user_id == user_id
        ]
        if len(user_convs) >= MAX_CONVERSATIONS_PER_USER:
            user_convs.sort(key=lambda c: c.updated_at)
            for old in user_convs[: len(user_convs) - MAX_CONVERSATIONS_PER_USER + 1]:
                self._conversations.pop(old.conversation_id, None)
                self.drop_checkpoint(old.thread_id)
        if len(self._conversations) >= MAX_CONVERSATIONS_GLOBAL:
            all_convs = sorted(self._conversations.values(), key=lambda c: c.updated_at)
            for old in all_convs[: len(all_convs) - MAX_CONVERSATIONS_GLOBAL + 1]:
                self._conversations.pop(old.conversation_id, None)
                self.drop_checkpoint(old.thread_id)

    def purge_user(self, user_id: uuid.UUID) -> int:
        """Drop all volatile conversations and checkpoints for a user (logout / deactivation)."""
        removed = 0
        with self._lock:
            to_drop = [
                (cid, rec.thread_id)
                for cid, rec in self._conversations.items()
                if rec.owner_user_id == user_id
            ]
            for cid, tid in to_drop:
                self._conversations.pop(cid, None)
                self.drop_checkpoint(tid)
                removed += 1
        return removed

    def create_conversation(self, ctx: AuthContext, now: datetime) -> ConversationRecord:
        conv_id = f"conv_{secrets.token_hex(12)}"
        thread_id = f"thr_{ctx.user_id.hex[:12]}_{secrets.token_hex(12)}"
        rec = ConversationRecord(
            conversation_id=conv_id,
            thread_id=thread_id,
            owner_user_id=ctx.user_id,
            owner_employee_id=ctx.employee_id,
            owner_role_at_creation=ctx.role,
            last_role=ctx.role,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._evict_if_needed_locked(ctx.user_id)
            self._conversations[conv_id] = rec
        return rec

    def append_message(self, rec: ConversationRecord, entry: StoredMessage) -> None:
        rec.messages.append(entry)
        if len(rec.messages) > MAX_MESSAGES_PER_CONVERSATION:
            del rec.messages[: len(rec.messages) - MAX_MESSAGES_PER_CONVERSATION]

    def get_owned_conversation(
        self, conversation_id: str, ctx: AuthContext
    ) -> tuple[ConversationRecord | None, bool]:
        """Returns ``(record, exists_for_other_user)``. Never leaks another user's record."""
        with self._lock:
            rec = self._conversations.get(conversation_id)
        if rec is None:
            return None, False
        if rec.owner_user_id != ctx.user_id or rec.owner_employee_id != ctx.employee_id:
            return None, True
        return rec, False

    def stage_draft(
        self,
        rec: ConversationRecord,
        ctx: AuthContext,
        *,
        canonical_input: PurchaseRequestInput,
        preview: PurchaseRequestPreview,
        source_channel: Literal["chat", "email"],
        vendor_source: str | None,
        disclosures: list[str],
        now: datetime,
        ttl_minutes: int,
    ) -> tuple[PendingDraft, str | None]:
        """Stage a new server-generated draft; returns ``(new_draft, superseded_draft_id)``."""
        draft_id = f"drf_{secrets.token_hex(12)}"
        draft = PendingDraft(
            draft_id=draft_id,
            conversation_id=rec.conversation_id,
            owner_user_id=ctx.user_id,
            owner_employee_id=ctx.employee_id,
            source_channel=source_channel,
            canonical_input=canonical_input,
            preview=preview,
            fingerprint=draft_fingerprint(preview, canonical_input),
            vendor_source=vendor_source,
            disclosures=disclosures,
            created_at=now,
            expires_at=now + timedelta(minutes=ttl_minutes),
        )
        superseded_id: str | None = None
        if rec.active_draft_id and rec.active_draft_id in rec.drafts:
            old = rec.drafts[rec.active_draft_id]
            if old.status == "pending_confirmation":
                old.status = "cancelled"
                superseded_id = old.draft_id
        rec.drafts[draft_id] = draft
        rec.active_draft_id = draft_id
        rec.updated_at = now
        return draft, superseded_id

    def has_checkpoint(self, thread_id: str) -> bool:
        try:
            tup = self.checkpointer.get_tuple({"configurable": {"thread_id": thread_id}})
            return tup is not None
        except Exception:
            return False

    def has_pending_interrupt(self, graph: object, thread_id: str) -> bool:
        """Verify the thread has an active LangGraph interrupt waiting at confirm_draft."""
        if not self.has_checkpoint(thread_id):
            return False
        try:
            snap = graph.get_state({"configurable": {"thread_id": thread_id}})  # type: ignore[attr-defined]
            return bool(getattr(snap, "next", ()))
        except Exception:
            return False

    def drop_checkpoint(self, thread_id: str) -> None:
        """Delete a thread's checkpoint (used on privilege downgrade or restart simulation)."""
        try:
            self.checkpointer.delete_thread(thread_id)
        except Exception:
            storage = getattr(self.checkpointer, "storage", None)
            if isinstance(storage, dict):
                storage.pop(thread_id, None)

    def visible_messages(
        self, rec: ConversationRecord, current_permissions: frozenset[Permission]
    ) -> list[AssistantMessageOut]:
        """Return messages with any turn requiring revoked permissions strictly redacted."""
        out: list[AssistantMessageOut] = []
        for entry in rec.messages:
            if entry.required_permissions and not entry.required_permissions.issubset(
                current_permissions
            ):
                out.append(
                    AssistantMessageOut(
                        message_id=entry.message.message_id,
                        role=entry.message.role,
                        content=REDACTED_MESSAGE,
                        created_at=entry.message.created_at,
                        capability_groups=entry.message.capability_groups,
                        execution_events=[],
                        tool_results=[],
                        record_refs=[],
                        policy_refs=[],
                        draft=None,
                        permission_denied=True,
                    )
                )
            else:
                out.append(entry.message)
        return out


_STORE = AssistantStore()


def get_assistant_store() -> AssistantStore:
    return _STORE
