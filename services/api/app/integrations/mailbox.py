"""Local sample mailbox adapter (Outlook simulation).

Reads only validated synthetic JSON email files from ``seed/sample_emails``.
Never accepts filesystem paths from callers or models: every lookup matches a
strictly validated ``message_id`` against the allowlisted directory catalog.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel

from app.core.config import API_DIR
from app.core.errors import AppError, NotFound

MAILBOX_INTEGRATION_LABEL = "Local sample mailbox — Outlook simulation."
MAILBOX_DISCLOSURE = (
    "Simulated local mailbox reading synthetic sample email files; "
    "no live Outlook or Microsoft Graph connection is used."
)
SAMPLE_EMAILS_DIR = (API_DIR / "seed" / "sample_emails").resolve()
EMAIL_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class SampleEmailSummary(BaseModel):
    message_id: str
    from_address: str
    to_address: str
    received_at: str
    subject: str
    provenance: str
    source_label: str = MAILBOX_INTEGRATION_LABEL


class SampleEmail(SampleEmailSummary):
    body: str


class SampleEmailListOut(BaseModel):
    source_label: str = MAILBOX_INTEGRATION_LABEL
    disclosure: str = MAILBOX_DISCLOSURE
    emails: list[SampleEmailSummary]


def _load_catalog(base_dir: Path | None = None) -> dict[str, SampleEmail]:
    root = (base_dir or SAMPLE_EMAILS_DIR).resolve()
    if not root.is_dir():
        return {}
    catalog: dict[str, SampleEmail] = {}
    for path in sorted(root.glob("*.json")):
        resolved = path.resolve()
        # Reject symlinks or anything resolving outside the restricted directory.
        if not resolved.is_file() or not resolved.is_relative_to(root):
            continue
        raw = json.loads(resolved.read_text(encoding="utf-8"))
        msg_id = str(raw.get("message_id", "")).strip()
        if not msg_id or not EMAIL_ID_PATTERN.match(msg_id):
            continue
        catalog[msg_id] = SampleEmail(
            message_id=msg_id,
            from_address=str(raw.get("from", "")),
            to_address=str(raw.get("to", "")),
            received_at=str(raw.get("received_at", "")),
            subject=str(raw.get("subject", "")),
            body=str(raw.get("body", "")),
            provenance=str(raw.get("_provenance", "synthetic_supplement")),
        )
    return catalog


def validate_email_id(email_id: str) -> str:
    cleaned = email_id.strip()
    if not cleaned or not EMAIL_ID_PATTERN.match(cleaned):
        raise AppError(
            "Invalid sample email identifier. Provide a valid message_id (e.g. SYN-MAIL-001).",
            code="INVALID_EMAIL_ID",
            status_code=422,
        )
    return cleaned


def list_sample_emails(base_dir: Path | None = None) -> SampleEmailListOut:
    catalog = _load_catalog(base_dir)
    summaries = [
        SampleEmailSummary(
            message_id=e.message_id,
            from_address=e.from_address,
            to_address=e.to_address,
            received_at=e.received_at,
            subject=e.subject,
            provenance=e.provenance,
        )
        for e in catalog.values()
    ]
    return SampleEmailListOut(emails=summaries)


def get_sample_email(email_id: str, base_dir: Path | None = None) -> SampleEmail:
    cleaned = validate_email_id(email_id)
    catalog = _load_catalog(base_dir)
    email = catalog.get(cleaned)
    if email is None:
        raise NotFound(f"No sample email found with id {cleaned!r}")
    return email
