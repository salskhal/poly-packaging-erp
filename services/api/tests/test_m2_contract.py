"""The frontend's generated API types must match the backend schema."""

from __future__ import annotations

from scripts.export_ts_types import OUT, generate


def test_frontend_api_types_are_up_to_date() -> None:
    assert OUT.read_text(encoding="utf-8") == generate(), (
        "apps/web/src/lib/api-types.gen.ts is stale: run "
        "`uv run python scripts/export_ts_types.py` in services/api")
