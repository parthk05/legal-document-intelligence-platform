"""Database engine and the tenant-scoped session.

All application queries go through `tenant_session`. It tells Postgres which firm the
transaction acts for, and row-level security does the rest (see the first migration).
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from legal_document_intelligence_platform.core.config import Settings


@lru_cache
def get_engine() -> Engine:
    """The app's engine. It connects as `ldip_app`, which cannot bypass row-level security."""
    return create_engine(Settings().database_url.get_secret_value(), pool_pre_ping=True)


@contextmanager
def tenant_session(engine: Engine, tenant_id: uuid.UUID) -> Iterator[Session]:
    """One transaction acting for one tenant. Commits on success, rolls back on error.

    `set_config(..., true)` is the parameterised form of `SET LOCAL`: the setting lasts
    until the transaction ends, so a pooled connection never carries a tenant to its
    next user.
    """
    with Session(engine) as session, session.begin():
        session.execute(
            text("select set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        yield session
