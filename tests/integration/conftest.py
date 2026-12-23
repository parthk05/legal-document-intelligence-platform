"""Fixtures that build a fresh, migrated database for each test run.

Needs `docker compose up -d postgres`. The throwaway database is dropped afterwards, so
your development data in `ldip` is never touched.
"""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from legal_document_intelligence_platform.core.config import Settings
from legal_document_intelligence_platform.db.models import (
    Document,
    Matter,
    Role,
    Tenant,
    User,
)

ROOT = Path(__file__).parents[2]


def migrate(url: str, revision: str = "head") -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, revision)


@pytest.fixture(scope="session")
def database_names() -> Iterator[tuple[str, str]]:
    """Create an empty database; yield (owner_url, app_url); drop it afterwards."""
    settings = Settings()
    owner = make_url(settings.migration_database_url.get_secret_value())
    app = make_url(settings.database_url.get_secret_value())
    name = f"ldip_test_{uuid.uuid4().hex[:8]}"

    admin = create_engine(owner, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield (
            owner.set(database=name).render_as_string(hide_password=False),
            app.set(database=name).render_as_string(hide_password=False),
        )
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def engines(database_names: tuple[str, str]) -> Iterator[tuple[Engine, Engine]]:
    """(owner_engine, app_engine) on a migrated database.

    The owner is a superuser: it ignores row-level security, so tests use it only to
    set up data. The app engine is what the product uses; pool_size=1 means every test
    reuses one connection, which is how a leaked tenant setting would show up.
    """
    owner_url, app_url = database_names
    migrate(owner_url)
    owner = create_engine(owner_url)
    app = create_engine(app_url, pool_size=1, max_overflow=0)
    yield owner, app
    owner.dispose()
    app.dispose()


@pytest.fixture
def owner_engine(engines: tuple[Engine, Engine]) -> Engine:
    return engines[0]


@pytest.fixture
def app_engine(engines: tuple[Engine, Engine]) -> Engine:
    return engines[1]


@dataclass(frozen=True)
class TenantData:
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    matter_id: uuid.UUID
    document_id: uuid.UUID


def seed_tenant(engine: Engine, name: str) -> TenantData:
    """Create a firm with one user, one matter and one document (as the owner)."""
    tenant = Tenant(name=name, slug=f"{name}-{uuid.uuid4().hex[:8]}")
    with Session(engine) as session, session.begin():
        session.add(tenant)
        session.flush()
        user = User(
            tenant_id=tenant.id, email=f"{name}@example.test", password_hash="x", role=Role.PARTNER
        )
        matter = Matter(tenant_id=tenant.id, name=f"{name} matter")
        session.add_all([user, matter])
        session.flush()
        document = Document(
            tenant_id=tenant.id,
            matter_id=matter.id,
            uploaded_by_id=user.id,
            filename=f"{name}.pdf",
            mime_type="application/pdf",
            size_bytes=10,
            sha256=uuid.uuid4().hex,
            storage_key=f"{tenant.id}/{matter.id}/original.pdf",
        )
        session.add(document)
        session.flush()
        return TenantData(tenant.id, user.id, matter.id, document.id)


@pytest.fixture
def firm_a(owner_engine: Engine) -> TenantData:
    return seed_tenant(owner_engine, "firm-a")


@pytest.fixture
def firm_b(owner_engine: Engine) -> TenantData:
    return seed_tenant(owner_engine, "firm-b")
