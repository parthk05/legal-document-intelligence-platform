"""Database safety tests. Run with: uv run pytest -m integration"""

import uuid

import pytest
from conftest import TenantData, migrate
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from legal_document_intelligence_platform.core.config import Settings
from legal_document_intelligence_platform.db.models import (
    AuditLog,
    Chunk,
    Document,
    Matter,
    Page,
)
from legal_document_intelligence_platform.db.session import tenant_session

pytestmark = pytest.mark.integration


def count(session: Session, table: str) -> int:
    return session.execute(text(f"select count(*) from {table}")).scalar_one()


# --- row-level security -------------------------------------------------------------


def test_every_table_forces_row_level_security(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                select c.relname, c.relrowsecurity, c.relforcerowsecurity,
                       (select count(*) from pg_policies p where p.tablename = c.relname)
                from pg_class c
                where c.relkind = 'r' and c.relnamespace = 'public'::regnamespace
                  and c.relname <> 'alembic_version'
                """
            )
        ).all()
    assert len(rows) == 12
    for name, enabled, forced, policies in rows:
        assert (enabled, forced, policies) == (True, True, 1), name


def test_tenant_sees_only_its_own_rows(
    app_engine: Engine, firm_a: TenantData, firm_b: TenantData
) -> None:
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        matters = session.query(Matter).all()
        assert [m.id for m in matters] == [firm_a.matter_id]
        assert count(session, "documents") == 1
        assert count(session, "users") == 1
        assert count(session, "tenants") == 1


def test_no_tenant_means_no_rows(app_engine: Engine, firm_a: TenantData) -> None:
    with Session(app_engine) as session:
        assert count(session, "matters") == 0
        assert count(session, "tenants") == 0


def test_tenant_setting_does_not_leak_through_the_connection_pool(
    app_engine: Engine, firm_a: TenantData
) -> None:
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        assert count(session, "matters") == 1
    # The pool has one connection, so this reuses the one that just acted for firm A.
    with Session(app_engine) as session:
        assert count(session, "matters") == 0


def test_cannot_write_a_row_for_another_tenant(
    app_engine: Engine, firm_a: TenantData, firm_b: TenantData
) -> None:
    with (
        pytest.raises(DBAPIError, match="row-level security"),
        tenant_session(app_engine, firm_a.tenant_id) as session,
    ):
        session.add(Matter(tenant_id=firm_b.tenant_id, name="planted"))
        session.flush()


def test_cannot_change_or_delete_another_tenants_rows(
    app_engine: Engine, owner_engine: Engine, firm_a: TenantData, firm_b: TenantData
) -> None:
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        changed = session.execute(
            text("update matters set name = 'hacked' where id = :id"), {"id": firm_b.matter_id}
        )
        deleted = session.execute(
            text("delete from matters where id = :id"), {"id": firm_b.matter_id}
        )
        assert (changed.rowcount, deleted.rowcount) == (0, 0)
    with Session(owner_engine) as session:
        assert session.get(Matter, firm_b.matter_id).name == "firm-b matter"  # type: ignore[union-attr]


def test_foreign_keys_cannot_point_into_another_tenant(
    app_engine: Engine, firm_a: TenantData, firm_b: TenantData
) -> None:
    """A foreign-key check ignores row-level security, so the key itself must refuse."""
    with (
        pytest.raises(IntegrityError, match="foreign key"),
        tenant_session(app_engine, firm_a.tenant_id) as session,
    ):
        session.add(
            Document(
                tenant_id=firm_a.tenant_id,
                matter_id=firm_b.matter_id,  # firm B's matter
                filename="x.pdf",
                mime_type="application/pdf",
                size_bytes=1,
                sha256=uuid.uuid4().hex,
                storage_key="x",
            )
        )
        session.flush()


# --- audit log ----------------------------------------------------------------------


def test_audit_log_is_append_only(app_engine: Engine, firm_a: TenantData) -> None:
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        session.add(AuditLog(tenant_id=firm_a.tenant_id, action="document.upload"))
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        assert count(session, "audit_log") == 1
    with (
        pytest.raises(ProgrammingError, match="permission denied"),
        tenant_session(app_engine, firm_a.tenant_id) as session,
    ):
        session.execute(text("update audit_log set action = 'edited'"))
    with (
        pytest.raises(ProgrammingError, match="permission denied"),
        tenant_session(app_engine, firm_a.tenant_id) as session,
    ):
        session.execute(text("delete from audit_log"))


# --- documents, search columns, deletes ----------------------------------------------


def test_same_file_is_stored_once_per_firm_but_may_exist_in_two_firms(
    app_engine: Engine, firm_a: TenantData, firm_b: TenantData
) -> None:
    def document(firm: TenantData, sha: str) -> Document:
        return Document(
            tenant_id=firm.tenant_id,
            matter_id=firm.matter_id,
            filename="copy.pdf",
            mime_type="application/pdf",
            size_bytes=1,
            sha256=sha,
            storage_key=f"k-{uuid.uuid4().hex}",
        )

    sha = uuid.uuid4().hex
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        session.add(document(firm_a, sha))
    with tenant_session(app_engine, firm_b.tenant_id) as session:
        session.add(document(firm_b, sha))
    with pytest.raises(IntegrityError), tenant_session(app_engine, firm_a.tenant_id) as session:
        session.add(document(firm_a, sha))
        session.flush()


def add_chunk(session: Session, firm: TenantData, **values: object) -> Chunk:
    defaults: dict[str, object] = {
        "tenant_id": firm.tenant_id,
        "matter_id": firm.matter_id,
        "document_id": firm.document_id,
        "position": 0,
        "header_text": "Lease | Clause 14.2, Termination | p. 3",
        "text": "Either party may terminate this agreement on thirty days notice.",
        "page_start": 3,
        "page_end": 3,
    }
    chunk = Chunk(**{**defaults, **values})
    session.add(chunk)
    session.flush()
    return chunk


def test_chunk_keyword_and_vector_search_work(app_engine: Engine, firm_a: TenantData) -> None:
    near = [1.0] + [0.0] * 1023
    far = [0.0, 1.0] + [0.0] * 1022
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        add_chunk(session, firm_a, position=0, embedding=near, embed_model="test")
        add_chunk(
            session,
            firm_a,
            position=1,
            header_text="Lease | Clause 5, Payment | p. 4",  # the header is searchable too
            text="Payment is due monthly.",
            embedding=far,
            embed_model="test",
        )

        # Postgres computed the search vectors; 'english' stems "terminating" to "terminat".
        hits = (
            session.execute(
                text(
                    "select position from chunks "
                    "where tsv_en @@ websearch_to_tsquery('english', 'terminating')"
                )
            )
            .scalars()
            .all()
        )
        assert hits == [0]
        simple = session.execute(
            text(
                "select count(*) from chunks "
                "where tsv_simple @@ websearch_to_tsquery('simple', 'monthly')"
            )
        ).scalar_one()
        assert simple == 1

        nearest = session.query(Chunk).order_by(Chunk.embedding.cosine_distance(near)).first()
        assert nearest is not None
        assert nearest.position == 0


def test_page_and_chunk_must_match_their_documents_matter(
    app_engine: Engine, firm_a: TenantData
) -> None:
    other_matter = uuid.uuid4()
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        session.add(Matter(id=other_matter, tenant_id=firm_a.tenant_id, name="second matter"))
    with (
        pytest.raises(IntegrityError, match="foreign key"),
        tenant_session(app_engine, firm_a.tenant_id) as session,
    ):
        # Right firm, right document, but the wrong matter for that document.
        session.add(
            Page(
                tenant_id=firm_a.tenant_id,
                matter_id=other_matter,
                document_id=firm_a.document_id,
                page_no=1,
                is_scanned=False,
            )
        )
        session.flush()


def test_deleting_a_user_keeps_their_documents(app_engine: Engine, firm_a: TenantData) -> None:
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        session.execute(text("delete from users where id = :id"), {"id": firm_a.user_id})
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        document = session.get(Document, firm_a.document_id)
        assert document is not None
        assert document.uploaded_by_id is None
        assert document.tenant_id == firm_a.tenant_id


def test_deleting_a_matter_removes_everything_under_it(
    app_engine: Engine, firm_a: TenantData
) -> None:
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        session.add(
            Page(
                tenant_id=firm_a.tenant_id,
                matter_id=firm_a.matter_id,
                document_id=firm_a.document_id,
                page_no=1,
                is_scanned=False,
            )
        )
        add_chunk(session, firm_a)
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        session.execute(text("delete from matters where id = :id"), {"id": firm_a.matter_id})
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        assert [count(session, t) for t in ("documents", "pages", "chunks")] == [0, 0, 0]


# --- migrations -----------------------------------------------------------------------


def test_migration_can_be_reversed_and_reapplied(database_names: tuple[str, str]) -> None:
    from alembic import command
    from alembic.config import Config
    from conftest import ROOT

    owner_url, _ = database_names
    name = make_url(owner_url).database + "_down"
    admin = create_engine(owner_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(owner_url).set(database=name).render_as_string(hide_password=False)
    engine = create_engine(url)
    try:
        migrate(url)
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.downgrade(config, "base")
        with engine.connect() as connection:
            tables = (
                connection.execute(
                    text("select tablename from pg_tables where schemaname = 'public'")
                )
                .scalars()
                .all()
            )
            functions = connection.execute(
                text("select count(*) from pg_proc where proname = 'app_tenant_id'")
            ).scalar_one()
        assert tables == ["alembic_version"]
        assert functions == 0
        migrate(url)  # and forward again
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def test_settings_point_at_the_app_role_not_the_owner() -> None:
    assert make_url(Settings().database_url.get_secret_value()).username == "ldip_app"


def test_call_costs_are_stored_without_rounding(app_engine: Engine, firm_a: TenantData) -> None:
    """A real call cost $0.00006398 and was once stored as $0.000064. No paid call needed."""
    import decimal

    from legal_document_intelligence_platform.llm.recorder import CallRecord, DbCallRecorder

    recorder = DbCallRecorder(app_engine, firm_a.tenant_id)
    cost = decimal.Decimal("0.00006398")
    recorder.record(
        CallRecord(
            tenant_id=firm_a.tenant_id, matter_id=None, document_id=None, task="t", tier="bulk",
            provider="groq", model="m", region=None, prompt="p", output="o", status="ok",
            error=None, input_tokens=262, output_tokens=54, latency_ms=1, cost_usd=cost,
        )
    )  # fmt: skip
    with tenant_session(app_engine, firm_a.tenant_id) as session:
        stored = session.execute(text("select cost_usd from llm_calls")).scalar_one()
    assert stored == cost
    assert recorder.spent_today() == cost
