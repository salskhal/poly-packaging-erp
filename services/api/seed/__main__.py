"""Seed CLI (run from services/api):

    uv run python -m seed import-workbook [--path FILE]   # original workbook
    uv run python -m seed synthetic                        # labelled supplements + demo logins
    uv run python -m seed all [--path FILE]                # both, in one transaction
    uv run python -m seed reset --confirm-destroy <dbname> # DESTRUCTIVE demo reset, then `all`
    uv run python -m seed rotate-demo-passwords            # dev-only: re-hash demo logins

Uses MIGRATION_DATABASE_URL (owner role). Ordinary seeding never deletes data.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import get_settings
from seed.importer import ImportReport
from seed.importer import import_workbook as run_import
from seed.synthetic import rotate_demo_passwords, seed_synthetic
from seed.workbook import WorkbookValidationError, read_workbook


def _merge(a: ImportReport, b: ImportReport) -> dict:
    out = a.summary()
    for k in ("inserted", "unchanged"):
        out[k] = {**out[k], **dict(getattr(b, k))}
    out["preserved_differs_from_source"].update({k: v for k, v in b.preserved.items() if v})
    out["source_counts"].update(b.source_counts)
    return out


def reset_database(session: Session, confirm: str, db_name: str, app_env: str) -> None:
    """DESTRUCTIVE: empties every application table. Explicit opt-in only."""
    if app_env == "production":
        raise SystemExit("refusing to reset with APP_ENV=production")
    if confirm != db_name:
        raise SystemExit(f"--confirm-destroy must equal the target database name ({db_name!r})")
    tables = session.execute(text(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'alembic_version'"
    )).scalars().all()
    session.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) +
                         " RESTART IDENTITY CASCADE"))
    for seq in ("purchase_request_number_seq", "purchase_order_number_seq"):
        session.execute(text(f"ALTER SEQUENCE {seq} RESTART WITH 1"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m seed")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("import-workbook", "all", "reset"):
        p = sub.add_parser(name)
        p.add_argument("--path", type=Path, default=None, help="workbook path")
        if name == "reset":
            p.add_argument("--confirm-destroy", required=True, metavar="DBNAME")
    sub.add_parser("synthetic")
    sub.add_parser("rotate-demo-passwords")
    parser.add_argument("--db-url", default=None, help="override MIGRATION_DATABASE_URL")
    args = parser.parse_args(argv)

    settings = get_settings()
    url = args.db_url or (settings.migration_database_url.get_secret_value()
                          if settings.migration_database_url else None)
    if not url:
        print("MIGRATION_DATABASE_URL is not set (see .env.example)", file=sys.stderr)
        return 2
    engine = create_engine(url)
    db_name = make_url(url).database or ""
    demo_pw = settings.demo_user_password.get_secret_value() if settings.demo_user_password else None

    try:
        with Session(engine) as session, session.begin():
            result: dict
            if args.cmd == "reset":
                reset_database(session, args.confirm_destroy, db_name, settings.app_env)
            if args.cmd in ("import-workbook", "all", "reset"):
                wb = read_workbook(args.path or settings.resolved_workbook_path())
                rep = run_import(session, wb)
                result = rep.summary()
                if args.cmd in ("all", "reset"):
                    result = _merge(rep, seed_synthetic(session, demo_password=demo_pw,
                                                        app_env=settings.app_env))
            elif args.cmd == "rotate-demo-passwords":
                result = {"demo_accounts_rotated": rotate_demo_passwords(
                    session, demo_password=demo_pw, app_env=settings.app_env)}
            else:
                result = seed_synthetic(session, demo_password=demo_pw,
                                        app_env=settings.app_env).summary()
    except WorkbookValidationError as exc:
        print(f"IMPORT FAILED - nothing was written.\n{exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - report meaningfully, transaction rolled back
        print(f"SEED FAILED - transaction rolled back: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(json.dumps({"command": args.cmd, "database": db_name, **result}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
