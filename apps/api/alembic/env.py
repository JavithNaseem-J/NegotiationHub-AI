"""Alembic environment for Neon PostgreSQL (NullPool, fail-closed URL resolution)."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from app.db.models import Base, create_db_engine, normalize_db_url

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _resolve_db_url() -> str:
    configured = (config.get_main_option("sqlalchemy.url") or "").strip()
    env_url = (os.getenv("DATABASE_URL") or "").strip()
    return normalize_db_url(configured or env_url)


def run_migrations_offline() -> None:
    """Run migrations in offline SQL generation mode."""
    context.configure(
        url=_resolve_db_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against an active database engine."""
    connectable = create_db_engine(_resolve_db_url())
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
