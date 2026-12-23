"""Alembic environment: migrations run as the table owner, not as the app role."""

from alembic import context
from sqlalchemy import create_engine

from legal_document_intelligence_platform.core.config import Settings
from legal_document_intelligence_platform.db import models  # noqa: F401  (registers the tables)
from legal_document_intelligence_platform.db.base import Base

config = context.config
target_metadata = Base.metadata


def database_url() -> str:
    # Tests point at a throwaway database through sqlalchemy.url.
    return config.get_main_option("sqlalchemy.url") or (
        Settings().migration_database_url.get_secret_value()
    )


def run_migrations_offline() -> None:
    context.configure(url=database_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
