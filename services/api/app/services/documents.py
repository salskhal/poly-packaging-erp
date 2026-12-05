"""Local policy library retrieval using PostgreSQL full-text search (SharePoint simulation).

Uses the existing ``documents`` and ``document_chunks`` tables with their persisted
``tsvector`` GIN index. Enforces ``docs:read`` and document classification rules
(``FINANCE_RESTRICTED`` requires ``finance:read``).
"""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.models import Document, DocumentChunk
from app.services.access import require
from app.services.auth import AuthContext

DOCUMENTS_INTEGRATION_LABEL = "Local policy library — SharePoint simulation."
DOCUMENTS_DISCLOSURE = (
    "Synthetic policy library stored locally in PostgreSQL and searched via full-text search; "
    "no live SharePoint or Microsoft Graph connection is used. Policy documents are informational "
    "and never grant application permissions."
)
MAX_EXCERPT_CHARS = 700
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{3,}")


class DocumentSummaryOut(BaseModel):
    doc_id: str
    title: str
    doc_type: str
    classification: str
    effective_date: date | None
    record_source: str


class DocumentListOut(BaseModel):
    source_label: str = DOCUMENTS_INTEGRATION_LABEL
    disclosure: str = DOCUMENTS_DISCLOSURE
    documents: list[DocumentSummaryOut]


class DocumentHitOut(BaseModel):
    doc_id: str
    title: str
    doc_type: str
    classification: str
    heading: str | None
    excerpt: str
    effective_date: date | None
    record_source: str
    rank: float


class DocumentSearchOut(BaseModel):
    query: str
    source_label: str = DOCUMENTS_INTEGRATION_LABEL
    disclosure: str = DOCUMENTS_DISCLOSURE
    hits: list[DocumentHitOut]
    total_hits: int


def _allowed_classifications(ctx: AuthContext) -> list[str]:
    allowed = ["INTERNAL"]
    if ctx.has(Permission.FINANCE_READ):
        allowed.append("FINANCE_RESTRICTED")
    return allowed


def _truncate(text_body: str, limit: int = MAX_EXCERPT_CHARS) -> str:
    cleaned = text_body.strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def list_documents(db: Session, ctx: AuthContext) -> DocumentListOut:
    require(db, ctx, Permission.DOCS_READ, resource="documents.list")
    allowed = _allowed_classifications(ctx)
    rows = db.scalars(
        select(Document).where(Document.classification.in_(allowed)).order_by(Document.doc_id)
    ).all()
    return DocumentListOut(
        documents=[
            DocumentSummaryOut(
                doc_id=d.doc_id,
                title=d.title,
                doc_type=d.doc_type,
                classification=d.classification,
                effective_date=d.effective_date,
                record_source=d.record_source,
            )
            for d in rows
        ]
    )


def search_documents(
    db: Session,
    ctx: AuthContext,
    *,
    query: str,
    limit: int = 5,
) -> DocumentSearchOut:
    require(db, ctx, Permission.DOCS_READ, resource="documents.search")
    cleaned = query.strip()
    limit = max(1, min(limit, 5))
    allowed = _allowed_classifications(ctx)
    if not cleaned:
        return DocumentSearchOut(query="", hits=[], total_hits=0)

    # Primary query: PostgreSQL websearch_to_tsquery over persisted GIN tsvector.
    tsq = func.websearch_to_tsquery("english", cleaned)
    rank_expr = func.ts_rank_cd(DocumentChunk.tsv, tsq)
    stmt = (
        select(Document, DocumentChunk, rank_expr.label("rank"))
        .join(Document, Document.doc_id == DocumentChunk.doc_id)
        .where(Document.classification.in_(allowed), DocumentChunk.tsv.op("@@")(tsq))
        .order_by(rank_expr.desc(), Document.doc_id, DocumentChunk.chunk_index)
        .limit(limit)
    )
    rows = db.execute(stmt).all()

    # Fallback 1: OR-ed lexemes for multi-word conversational questions where not every word
    # appears in the same chunk (e.g. "approval policy for purchases above 100k").
    if not rows:
        tokens = list(dict.fromkeys(TOKEN_RE.findall(cleaned)))[:10]
        if tokens:
            or_query = " OR ".join(tokens)
            tsq_or = func.websearch_to_tsquery("english", or_query)
            rank_or = func.ts_rank_cd(DocumentChunk.tsv, tsq_or)
            rows = db.execute(
                select(Document, DocumentChunk, rank_or.label("rank"))
                .join(Document, Document.doc_id == DocumentChunk.doc_id)
                .where(Document.classification.in_(allowed), DocumentChunk.tsv.op("@@")(tsq_or))
                .order_by(rank_or.desc(), Document.doc_id, DocumentChunk.chunk_index)
                .limit(limit)
            ).all()

    # Fallback 2: case-insensitive substring match for rule/document codes (e.g. BR07, POL-PROC).
    if not rows:
        tokens = list(dict.fromkeys(TOKEN_RE.findall(cleaned)))[:6]
        if tokens:
            conds = []
            for tok in tokens:
                like = f"%{tok}%"
                conds.extend(
                    [
                        Document.doc_id.ilike(like),
                        Document.title.ilike(like),
                        DocumentChunk.heading.ilike(like),
                        DocumentChunk.body.ilike(like),
                    ]
                )
            fallback_rows = db.execute(
                select(Document, DocumentChunk)
                .join(Document, Document.doc_id == DocumentChunk.doc_id)
                .where(Document.classification.in_(allowed), or_(*conds))
                .order_by(Document.doc_id, DocumentChunk.chunk_index)
                .limit(limit)
            ).all()
            rows = [(d, c, 0.01) for d, c in fallback_rows]

    hits = [
        DocumentHitOut(
            doc_id=doc.doc_id,
            title=doc.title,
            doc_type=doc.doc_type,
            classification=doc.classification,
            heading=chunk.heading,
            excerpt=_truncate(chunk.body),
            effective_date=doc.effective_date,
            record_source=doc.record_source,
            rank=round(float(rank), 4),
        )
        for doc, chunk, rank in rows
    ]
    return DocumentSearchOut(query=cleaned, hits=hits, total_hits=len(hits))
