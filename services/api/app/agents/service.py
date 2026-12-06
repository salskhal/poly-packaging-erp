"""High-level assistant orchestration service called by the thin FastAPI router."""

from __future__ import annotations

import secrets
import time as pytime
from typing import Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from sqlalchemy.orm import Session

from app.agents.drafts import (
    PERSISTENCE_NOTICE,
    AssistantStore,
    ConversationRecord,
    PendingDraft,
    StoredMessage,
    draft_fingerprint,
    get_assistant_store,
)
from app.agents.extraction import ExtractorCallable, wrap_untrusted_text
from app.agents.graph import compile_assistant_graph, default_ollama_model, run_with_runtime
from app.agents.grounding import deterministic_summary
from app.agents.tools import (
    ToolRuntime,
    capabilities_for_context,
    spec_to_out,
    specs_for_context,
)
from app.core.config import Settings
from app.core.errors import AppError, NotFound
from app.core.permissions import Permission
from app.integrations import mailbox, ollama
from app.models import IdempotencyRecord
from app.schemas.assistant import (
    AssistantMessageOut,
    AssistantStatusOut,
    CapabilityGroup,
    ConversationOut,
    DraftActionResult,
    DraftCancelInput,
    DraftConfirmInput,
    ExecutionEvent,
    MessageInput,
    PurchaseRequestDraftOut,
    RecordRef,
)
from app.schemas.workflow import PurchaseRequestResult
from app.services import access, audit, documents, purchasing
from app.services.auth import AuthContext
from app.services.commands import BusinessError, BusinessTime

# Refusals of purchasing.submit that say "try again", not "these terms are no longer valid".
RETRYABLE_SUBMIT_CODES = frozenset({"CONCURRENT_MODIFICATION", "REQUEST_IN_PROGRESS"})


def _get_owned_or_404(
    db: Session,
    store: AssistantStore,
    ctx: AuthContext,
    conversation_id: str,
) -> ConversationRecord:
    rec, exists_other = store.get_owned_conversation(conversation_id, ctx)
    if rec is not None:
        return rec
    if exists_other:
        audit.record(
            db,
            action="authz.resource_out_of_scope",
            outcome="denied",
            actor_employee_id=ctx.employee_id,
            actor_type=ctx.actor_type,
            entity_type="assistant_conversation",
            entity_id=conversation_id,
            details={"conversation_id": conversation_id, "resource": "assistant.conversation"},
        )
        db.commit()
    raise NotFound(f"No assistant conversation found with id {conversation_id!r}")


def _enforce_role_change_hygiene(
    store: AssistantStore,
    rec: ConversationRecord,
    human_ctx: AuthContext,
    agent_ctx: AuthContext,
) -> None:
    """Prevent restricted data or privileges from surviving a role change inside an
    existing conversation. Drops the volatile LangGraph checkpoint if the user's role
    changed or any prior turn used permissions the user no longer holds."""
    role_changed = rec.last_role != human_ctx.role
    revoked = any(
        entry.required_permissions and not entry.required_permissions.issubset(human_ctx.permissions)
        for entry in rec.messages
    )
    if role_changed or revoked:
        store.drop_checkpoint(rec.thread_id)
        if not agent_ctx.has(Permission.PR_CREATE):
            for draft in rec.drafts.values():
                if draft.status == "pending_confirmation":
                    draft.status = "stale"
        rec.last_role = human_ctx.role


def _active_draft_out(
    rec: ConversationRecord, agent_ctx: AuthContext, now: BusinessTime
) -> PurchaseRequestDraftOut | None:
    if not agent_ctx.has(Permission.PR_CREATE):
        return None
    if not rec.active_draft_id or rec.active_draft_id not in rec.drafts:
        return None
    draft = rec.drafts[rec.active_draft_id]
    if draft.status != "pending_confirmation":
        return None
    if draft.is_expired(now.now):
        draft.status = "expired"
        return None
    return draft.to_out(now.now)


def get_status(
    db: Session,
    ctx: AuthContext,
    *,
    settings: Settings,
) -> AssistantStatusOut:
    access.require(db, ctx, Permission.ASSISTANT_USE, resource="assistant.status")
    agent_ctx = access.agent_context(ctx)
    probe_res = ollama.probe(settings.ollama_base_url, settings.ollama_model)
    specs = specs_for_context(agent_ctx)
    return AssistantStatusOut(
        ollama_reachable=bool(probe_res.get("reachable")),
        model=str(probe_res.get("model", settings.ollama_model)),
        model_installed=probe_res.get("model_installed")
        if isinstance(probe_res.get("model_installed"), bool)
        else None,
        available_tools=[spec_to_out(s) for s in specs],
        available_capabilities=capabilities_for_context(agent_ctx),
        integration_labels={
            "mailbox": mailbox.MAILBOX_INTEGRATION_LABEL,
            "documents": documents.DOCUMENTS_INTEGRATION_LABEL,
            "notifications": "In-app notifications (real); Teams & Email (simulated outbox).",
        },
        persistence_notice=PERSISTENCE_NOTICE,
    )


def start_conversation(
    db: Session,
    ctx: AuthContext,
    *,
    time: BusinessTime,
    store: AssistantStore | None = None,
) -> ConversationOut:
    access.require(db, ctx, Permission.ASSISTANT_USE, resource="assistant.conversation.create")
    st = store or get_assistant_store()
    agent_ctx = access.agent_context(ctx)
    rec = st.create_conversation(ctx, time.now)
    audit.record(
        db,
        action="assistant.conversation_started",
        outcome="success",
        actor_employee_id=ctx.employee_id,
        actor_type="human",
        entity_type="assistant_conversation",
        entity_id=rec.conversation_id,
        details={"conversation_id": rec.conversation_id},
    )
    db.commit()
    return ConversationOut(
        conversation_id=rec.conversation_id,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
        messages=[],
        active_draft=None,
        available_capabilities=capabilities_for_context(agent_ctx),
        persistence_notice=PERSISTENCE_NOTICE,
    )


def get_conversation(
    db: Session,
    ctx: AuthContext,
    conversation_id: str,
    *,
    time: BusinessTime,
    store: AssistantStore | None = None,
) -> ConversationOut:
    access.require(db, ctx, Permission.ASSISTANT_USE, resource="assistant.conversation.read")
    st = store or get_assistant_store()
    agent_ctx = access.agent_context(ctx)
    rec = _get_owned_or_404(db, st, ctx, conversation_id)
    with rec.lock:
        _enforce_role_change_hygiene(st, rec, ctx, agent_ctx)
        msgs = st.visible_messages(rec, ctx.permissions)
        active = _active_draft_out(rec, agent_ctx, time)
    return ConversationOut(
        conversation_id=rec.conversation_id,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
        messages=msgs,
        active_draft=active,
        available_capabilities=capabilities_for_context(agent_ctx),
        persistence_notice=PERSISTENCE_NOTICE,
    )


def send_message(
    db: Session,
    ctx: AuthContext,
    conversation_id: str,
    data: MessageInput,
    *,
    time: BusinessTime,
    settings: Settings,
    store: AssistantStore | None = None,
    llm: BaseChatModel | None = None,
    extractor: ExtractorCallable | None = None,
) -> AssistantMessageOut:
    access.require(db, ctx, Permission.ASSISTANT_USE, resource="assistant.message")
    st = store or get_assistant_store()
    agent_ctx = access.agent_context(ctx)
    rec = _get_owned_or_404(db, st, ctx, conversation_id)

    source_channel: Literal["chat", "email"] = "chat"
    llm_input_text = data.message
    user_display_text = data.message

    if data.sample_email_id:
        access.require(db, agent_ctx, Permission.PR_CREATE, resource="assistant.sample_emails")
        email = mailbox.get_sample_email(data.sample_email_id)
        source_channel = "email"
        user_display_text = f"[Sample email {email.message_id}: {email.subject}]\n{data.message}"
        llm_input_text = (
            f"The user selected sample email {email.message_id!r} "
            f"({mailbox.MAILBOX_INTEGRATION_LABEL}). "
            f"User request: {data.message}\n"
            f"Call extract_purchase_request_from_email with email_id={email.message_id!r} "
            "to inspect and extract it.\n"
            + wrap_untrusted_text(
                f"EMAIL PREVIEW {email.message_id}",
                f"Subject: {email.subject}\nFrom: {email.from_address}",
            )
        )

    started = pytime.perf_counter()
    with rec.lock:
        _enforce_role_change_hygiene(st, rec, ctx, agent_ctx)

        # If a prior draft was left paused or invalidated at LangGraph interrupt(),
        # clear it cleanly before starting a new conversational turn.
        if rec.active_draft_id and rec.active_draft_id in rec.drafts:
            old_draft = rec.drafts[rec.active_draft_id]
            if old_draft.status == "pending_confirmation":
                old_draft.status = "cancelled"
                audit.record(
                    db,
                    action="assistant.draft_cancelled",
                    outcome="success",
                    actor_employee_id=ctx.employee_id,
                    actor_type="human",
                    entity_type="purchase_request_draft",
                    entity_id=old_draft.draft_id,
                    details={
                        "conversation_id": rec.conversation_id,
                        "draft_id": old_draft.draft_id,
                        "reason": "superseded_by_new_message",
                    },
                )
                db.commit()
                st.drop_checkpoint(rec.thread_id)
            elif old_draft.status in ("expired", "stale"):
                st.drop_checkpoint(rec.thread_id)

        user_msg_out = AssistantMessageOut(
            message_id=f"msg_{secrets.token_hex(8)}",
            role="user",
            content=user_display_text,
            created_at=time.now,
        )

        rt = ToolRuntime(
            db=db,
            human_ctx=ctx,
            agent_ctx=agent_ctx,
            time=time,
            settings=settings,
            store=st,
            conversation=rec,
            extractor=extractor,
            source_channel=source_channel,
        )
        graph = compile_assistant_graph(st)
        model = llm or default_ollama_model(settings)

        try:
            state = run_with_runtime(
                graph,
                {"messages": [HumanMessage(content=llm_input_text)], "turn_tool_calls": 0},
                runtime=rt,
                llm=model,
            )
        except AppError as exc:
            audit.record(
                db,
                action="assistant.inference_failed",
                outcome="failed",
                actor_employee_id=agent_ctx.employee_id,
                actor_type=agent_ctx.actor_type,
                on_behalf_of_employee_id=ctx.employee_id,
                entity_type="assistant_conversation",
                entity_id=rec.conversation_id,
                details={
                    "conversation_id": rec.conversation_id,
                    "code": exc.code,
                    "model": settings.ollama_model,
                },
            )
            db.commit()
            raise

        st.append_message(rec, StoredMessage(message=user_msg_out))

        latency_ms = int((pytime.perf_counter() - started) * 1000)

        draft_out: PurchaseRequestDraftOut | None = None
        if rt.staged_draft is not None:
            draft_out = rt.staged_draft.to_out(time.now)
            rt.execution_events.append(
                ExecutionEvent(
                    step=len(rt.execution_events) + 1,
                    kind="interrupt",
                    capability_group="procurement",
                    tool_name="draft_purchase_request",
                    label="Awaiting explicit human confirmation",
                    status="awaiting_confirmation",
                )
            )
            content = deterministic_summary(rt.tool_results, draft_out)
            grounding_corrected = False
        else:
            content = str(state.get("final_response") or "").strip()
            grounding_corrected = bool(state.get("grounding_corrected", False))
            if not content:
                content = deterministic_summary(rt.tool_results, None)

        caps: list[CapabilityGroup] = []
        for b in rt.tool_results:
            if b.capability_group not in caps:
                caps.append(b.capability_group)

        assistant_msg = AssistantMessageOut(
            message_id=f"msg_{secrets.token_hex(8)}",
            role="assistant",
            content=content,
            created_at=time.now,
            capability_groups=caps,
            execution_events=rt.execution_events,
            tool_results=rt.tool_results,
            record_refs=rt.record_refs,
            policy_refs=rt.policy_refs,
            draft=draft_out,
            clarification_needed=rt.clarification_needed,
            permission_denied=rt.permission_denied,
            grounding_corrected=grounding_corrected,
            model_used=settings.ollama_model,
            latency_ms=latency_ms,
        )
        st.append_message(
            rec,
            StoredMessage(
                message=assistant_msg,
                required_permissions=frozenset(rt.used_permissions),
            ),
        )
        rec.updated_at = time.now
        return assistant_msg


def confirm_draft(
    db: Session,
    ctx: AuthContext,
    conversation_id: str,
    data: DraftConfirmInput,
    *,
    time: BusinessTime,
    settings: Settings,
    store: AssistantStore | None = None,
    llm: BaseChatModel | None = None,
) -> DraftActionResult:
    """Explicit human confirmation handler for a server-generated purchase request draft.

    Re-checks conversation ownership, draft ownership, expiry, consumption/cancellation,
    live user permissions, and material draft freshness before resuming LangGraph to
    execute the deterministic ``purchasing.submit`` service.
    """
    access.require(db, ctx, Permission.ASSISTANT_USE, resource="assistant.draft.confirm")
    agent_ctx = access.agent_context(ctx)
    access.require(db, agent_ctx, Permission.PR_CREATE, resource="purchase_requests.create")

    st = store or get_assistant_store()
    rec = _get_owned_or_404(db, st, ctx, conversation_id)

    with rec.lock:
        _enforce_role_change_hygiene(st, rec, ctx, agent_ctx)

        draft: PendingDraft | None = rec.drafts.get(data.draft_id)
        if (
            draft is None
            or draft.owner_user_id != ctx.user_id
            or draft.owner_employee_id != ctx.employee_id
        ):
            audit.record(
                db,
                action="authz.resource_out_of_scope",
                outcome="denied",
                actor_employee_id=ctx.employee_id,
                actor_type="human",
                entity_type="purchase_request_draft",
                entity_id=data.draft_id,
                details={"conversation_id": conversation_id, "draft_id": data.draft_id},
            )
            db.commit()
            raise NotFound(f"No draft found with id {data.draft_id!r} in this conversation")

        with draft.lock:
            # 1. Recover durable PostgreSQL commit if a previous attempt committed the PR
            #    and then failed before updating volatile in-memory draft state.
            recovered_commit = False
            if draft.status != "confirmed" or draft.submitted_result is None:
                stored_idem = db.get(IdempotencyRecord, (ctx.user_id, draft.idempotency_key))
                if (
                    stored_idem is not None
                    and stored_idem.state == "COMPLETED"
                    and isinstance(stored_idem.response_body, dict)
                ):
                    draft.status = "confirmed"
                    draft.submitted_result = PurchaseRequestResult.model_validate(
                        stored_idem.response_body
                    )
                    recovered_commit = True
                    st.drop_checkpoint(rec.thread_id)
                    audit.record(
                        db,
                        action="assistant.draft_confirmed",
                        outcome="success",
                        actor_employee_id=ctx.employee_id,
                        actor_type="human",
                        entity_type="purchase_request",
                        entity_id=draft.submitted_result.pr_id,
                        details={
                            "conversation_id": rec.conversation_id,
                            "draft_id": draft.draft_id,
                            "pr_id": draft.submitted_result.pr_id,
                            "status": draft.submitted_result.status,
                            "channel": draft.source_channel,
                            "recovered": True,
                        },
                    )
                    db.commit()

            # 2. Already confirmed -> safe idempotent replay (survives retries & response failures).
            if draft.status == "confirmed" and draft.submitted_result is not None:
                pr_res = draft.submitted_result
                draft_out = draft.to_out(time.now)
                msg = AssistantMessageOut(
                    message_id=f"msg_{secrets.token_hex(8)}",
                    role="assistant",
                    content=(
                        f"Purchase request {pr_res.pr_id} was already submitted from draft "
                        f"{draft.draft_id} ({pr_res.status}). No duplicate request was created."
                    ),
                    created_at=time.now,
                    capability_groups=["procurement"],
                    execution_events=[
                        ExecutionEvent(
                            step=1,
                            kind="submission",
                            capability_group="procurement",
                            label=f"Idempotent replay for {pr_res.pr_id}",
                            status="ok",
                        )
                    ],
                    record_refs=[
                        RecordRef(
                            entity_type="purchase_request",
                            entity_id=pr_res.pr_id,
                            label=f"{pr_res.pr_id} · {pr_res.status}",
                            href=f"/purchase-requests/{pr_res.pr_id}",
                        )
                    ],
                    draft=draft_out,
                )
                if recovered_commit:
                    st.append_message(
                        rec,
                        StoredMessage(
                            message=msg,
                            required_permissions=frozenset(
                                {Permission.PR_CREATE, Permission.COMMERCIAL_READ}
                            ),
                        ),
                    )
                    rec.updated_at = time.now
                return DraftActionResult(
                    conversation_id=rec.conversation_id,
                    draft=draft_out,
                    purchase_request=pr_res,
                    assistant_message=msg,
                )

            # 3. Cancelled or stale drafts cannot be confirmed.
            if draft.status == "cancelled":
                raise AppError(
                    "This draft was already cancelled and cannot be confirmed.",
                    code="DRAFT_CANCELLED",
                    status_code=409,
                )
            if draft.status == "stale":
                raise AppError(
                    "This draft is stale because underlying business data or permissions changed. "
                    "Review the updated draft.",
                    code="DRAFT_STALE",
                    status_code=409,
                )

            # 4. Expiry check.
            if draft.status == "expired" or draft.is_expired(time.now):
                draft.status = "expired"
                audit.record(
                    db,
                    action="assistant.draft_expired",
                    outcome="denied",
                    actor_employee_id=ctx.employee_id,
                    actor_type="human",
                    entity_type="purchase_request_draft",
                    entity_id=draft.draft_id,
                    details={"conversation_id": rec.conversation_id, "draft_id": draft.draft_id},
                )
                db.commit()
                raise AppError(
                    "This purchase request draft has expired. "
                    "Ask the assistant to prepare a fresh draft.",
                    code="DRAFT_EXPIRED",
                    status_code=409,
                )

            # 5. Verify LangGraph checkpoint is actively paused at interrupt().
            graph = compile_assistant_graph(st)
            if not st.has_pending_interrupt(graph, rec.thread_id):
                draft.status = "expired"
                audit.record(
                    db,
                    action="assistant.checkpoint_lost",
                    outcome="failed",
                    actor_employee_id=ctx.employee_id,
                    actor_type="human",
                    entity_type="purchase_request_draft",
                    entity_id=draft.draft_id,
                    details={"conversation_id": rec.conversation_id, "draft_id": draft.draft_id},
                )
                db.commit()
                raise AppError(
                    "Conversation state was lost (for example after a server restart). "
                    "No purchase request was submitted; please start a new draft.",
                    code="CONVERSATION_STATE_LOST",
                    status_code=409,
                )

            # 6. Revalidate all business conditions & material draft details BEFORE submitting.
            fresh_preview = purchasing.preview(
                db, agent_ctx, draft.canonical_input, time=time, tz=settings.tz
            )
            if not fresh_preview.can_submit:
                draft.status = "stale"
                first_issue = fresh_preview.issues[0]
                audit.record(
                    db,
                    action="assistant.draft_stale",
                    outcome="denied",
                    actor_employee_id=ctx.employee_id,
                    actor_type="human",
                    entity_type="purchase_request_draft",
                    entity_id=draft.draft_id,
                    details={
                        "conversation_id": rec.conversation_id,
                        "draft_id": draft.draft_id,
                        "codes": [i.code for i in fresh_preview.issues],
                    },
                )
                db.commit()
                raise AppError(
                    f"Cannot submit draft: {first_issue.message}",
                    code=first_issue.code,
                    status_code=409,
                    details={
                        "issues": [i.model_dump() for i in fresh_preview.issues],
                        **(
                            {"duplicate": fresh_preview.duplicate.model_dump()}
                            if fresh_preview.duplicate
                            else {}
                        ),
                    },
                )

            fresh_fp = draft_fingerprint(fresh_preview, draft.canonical_input)
            if fresh_fp != draft.fingerprint:
                draft.status = "stale"
                replacement, _ = st.stage_draft(
                    rec,
                    ctx,
                    canonical_input=draft.canonical_input,
                    preview=fresh_preview,
                    source_channel=draft.source_channel,
                    vendor_source=draft.vendor_source,
                    disclosures=[
                        *draft.disclosures,
                        "Underlying price, vendor, or approval routing changed since preview; "
                        "fresh confirmation is required.",
                    ],
                    now=time.now,
                    ttl_minutes=settings.assistant_draft_ttl_minutes,
                )
                audit.record(
                    db,
                    action="assistant.draft_stale",
                    outcome="denied",
                    actor_employee_id=ctx.employee_id,
                    actor_type="human",
                    entity_type="purchase_request_draft",
                    entity_id=draft.draft_id,
                    details={
                        "conversation_id": rec.conversation_id,
                        "draft_id": draft.draft_id,
                        "code": "DRAFT_STALE",
                    },
                )
                db.commit()
                raise AppError(
                    "Material draft details (pricing, vendor, or approval routing) changed after "
                    "preview. The old draft was rejected; review the updated values and confirm.",
                    code="DRAFT_STALE",
                    status_code=409,
                    details={
                        "replacement_draft": replacement.to_out(time.now).model_dump(mode="json")
                    },
                )

            # 7. Resume LangGraph interrupt -> deterministic submit_draft node!
            rt = ToolRuntime(
                db=db,
                human_ctx=ctx,
                agent_ctx=agent_ctx,
                time=time,
                settings=settings,
                store=st,
                conversation=rec,
                source_channel=draft.source_channel,
            )
            model = llm or default_ollama_model(settings)
            try:
                state = run_with_runtime(
                    graph,
                    Command(resume={"decision": "confirm", "draft_id": draft.draft_id}),
                    runtime=rt,
                    llm=model,
                )
            except BusinessError as exc:
                # A transient refusal (lock timeout, a concurrent identical request) changes
                # nothing: the draft stays confirmable. Any other refusal invalidates it.
                if exc.code not in RETRYABLE_SUBMIT_CODES:
                    draft.status = "stale"
                raise

            outcome = state.get("submission_outcome") or {}
            if draft.submitted_result is None:
                if outcome.get("result"):
                    draft.submitted_result = PurchaseRequestResult.model_validate(outcome["result"])
                else:
                    raise AppError(
                        "Draft confirmation did not produce a purchase request result.",
                        code="CONFIRMATION_FAILED",
                        status_code=409,
                    )

            pr_res = draft.submitted_result
            draft_out = draft.to_out(time.now)
            final_text = str(
                state.get("final_response")
                or f"Purchase request {pr_res.pr_id} submitted ({pr_res.status})."
            )
            assistant_msg = AssistantMessageOut(
                message_id=f"msg_{secrets.token_hex(8)}",
                role="assistant",
                content=final_text,
                created_at=time.now,
                capability_groups=["procurement"],
                execution_events=[
                    ExecutionEvent(
                        step=1,
                        kind="submission",
                        capability_group="procurement",
                        label=f"Submitted validated purchase request {pr_res.pr_id}",
                        status="ok",
                    )
                ],
                record_refs=[
                    RecordRef(
                        entity_type="purchase_request",
                        entity_id=pr_res.pr_id,
                        label=f"{pr_res.pr_id} · {pr_res.status}",
                        href=f"/purchase-requests/{pr_res.pr_id}",
                    )
                ],
                draft=draft_out,
            )
            st.append_message(
                rec,
                StoredMessage(
                    message=assistant_msg,
                    required_permissions=frozenset({Permission.PR_CREATE, Permission.COMMERCIAL_READ}),
                ),
            )
            rec.updated_at = time.now
            return DraftActionResult(
                conversation_id=rec.conversation_id,
                draft=draft_out,
                purchase_request=pr_res,
                assistant_message=assistant_msg,
            )


def cancel_draft(
    db: Session,
    ctx: AuthContext,
    conversation_id: str,
    data: DraftCancelInput,
    *,
    time: BusinessTime,
    settings: Settings,
    store: AssistantStore | None = None,
    llm: BaseChatModel | None = None,
) -> DraftActionResult:
    access.require(db, ctx, Permission.ASSISTANT_USE, resource="assistant.draft.cancel")
    agent_ctx = access.agent_context(ctx)
    st = store or get_assistant_store()
    rec = _get_owned_or_404(db, st, ctx, conversation_id)

    with rec.lock:
        _enforce_role_change_hygiene(st, rec, ctx, agent_ctx)

        draft = rec.drafts.get(data.draft_id)
        if (
            draft is None
            or draft.owner_user_id != ctx.user_id
            or draft.owner_employee_id != ctx.employee_id
        ):
            audit.record(
                db,
                action="authz.resource_out_of_scope",
                outcome="denied",
                actor_employee_id=ctx.employee_id,
                actor_type="human",
                entity_type="purchase_request_draft",
                entity_id=data.draft_id,
                details={"conversation_id": conversation_id, "draft_id": data.draft_id},
            )
            db.commit()
            raise NotFound(f"No draft found with id {data.draft_id!r} in this conversation")

        with draft.lock:
            if draft.status == "confirmed":
                raise AppError(
                    "This draft was already confirmed and submitted. "
                    "Cancel the resulting purchase request from its detail page if needed.",
                    code="DRAFT_ALREADY_CONFIRMED",
                    status_code=409,
                )
            if draft.status == "pending_confirmation":
                graph = compile_assistant_graph(st)
                if st.has_pending_interrupt(graph, rec.thread_id):
                    rt = ToolRuntime(
                        db=db,
                        human_ctx=ctx,
                        agent_ctx=agent_ctx,
                        time=time,
                        settings=settings,
                        store=st,
                        conversation=rec,
                        source_channel=draft.source_channel,
                    )
                    model = llm or default_ollama_model(settings)
                    run_with_runtime(
                        graph,
                        Command(resume={"decision": "cancel", "draft_id": draft.draft_id}),
                        runtime=rt,
                        llm=model,
                    )
                else:
                    draft.status = "cancelled"
                    st.drop_checkpoint(rec.thread_id)
                    audit.record(
                        db,
                        action="assistant.draft_cancelled",
                        outcome="success",
                        actor_employee_id=ctx.employee_id,
                        actor_type="human",
                        entity_type="purchase_request_draft",
                        entity_id=draft.draft_id,
                        details={"conversation_id": rec.conversation_id, "draft_id": draft.draft_id},
                    )
                    db.commit()

            draft_out = draft.to_out(time.now)
            assistant_msg = AssistantMessageOut(
                message_id=f"msg_{secrets.token_hex(8)}",
                role="assistant",
                content=f"Draft {draft.draft_id} was cancelled. No purchase request was created.",
                created_at=time.now,
                capability_groups=["procurement"],
                execution_events=[
                    ExecutionEvent(
                        step=1,
                        kind="refusal",
                        capability_group="procurement",
                        label=f"Cancelled draft {draft.draft_id}",
                        status="ok",
                    )
                ],
                draft=draft_out,
            )
            st.append_message(
                rec,
                StoredMessage(
                    message=assistant_msg,
                    required_permissions=frozenset({Permission.PR_CREATE, Permission.COMMERCIAL_READ}),
                ),
            )
            rec.updated_at = time.now
            return DraftActionResult(
                conversation_id=rec.conversation_id,
                draft=draft_out,
                purchase_request=None,
                assistant_message=assistant_msg,
            )
