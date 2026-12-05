"""Alembic environment. Migrations always run as the schema OWNER role
(MIGRATION_DATABASE_URL), never as the least-privilege runtime role.
Override the URL with:  alembic -x db_url=postgresql+psycopg://...  upgrade head"""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.models import Base

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    x = context.get_x_argument(as_dictionary=True)
    if x.get("db_url"):
        return x["db_url"]
    s = get_settings()
    if s.migration_database_url is None:
        raise RuntimeError("MIGRATION_DATABASE_URL is not set (see .env.example)")
    return s.migration_database_url.get_secret_value()


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True,
                      compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          compare_type=True, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
