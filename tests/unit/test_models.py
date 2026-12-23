import importlib.util
from pathlib import Path

from legal_document_intelligence_platform.db import models  # noqa: F401
from legal_document_intelligence_platform.db.base import Base

MIGRATION = Path(__file__).parents[2] / "alembic" / "versions" / "0001_initial_schema.py"


def test_every_firm_table_is_listed_for_row_level_security() -> None:
    """Adding a table with tenant_id but forgetting its RLS policy would be a data leak."""
    spec = importlib.util.spec_from_file_location("initial_schema", MIGRATION)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with_tenant_id = {t.name for t in Base.metadata.sorted_tables if "tenant_id" in t.c}
    assert set(migration.TENANT_TABLES) == with_tenant_id


def test_only_the_tenants_table_lacks_tenant_id() -> None:
    without = {t.name for t in Base.metadata.sorted_tables if "tenant_id" not in t.c}
    assert without == {"tenants"}
