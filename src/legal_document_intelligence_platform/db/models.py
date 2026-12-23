"""Tables for tenants, matters, documents and their extracted text.

Two safety ideas run through this file:

1. Every firm-owned table has `tenant_id`. Row-level security (the migration) hides rows
   whose tenant_id differs from the session's.
2. Foreign keys include tenant_id (and matter_id). A foreign-key check ignores row-level
   security, so with a plain `matter_id` column a firm could attach a document to another
   firm's matter if it knew the id. With composite keys, Postgres itself refuses.

Later phases add clauses, extractions, findings, reviews, conversations and messages.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    Enum,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql_text  # a column below is also called `text`
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from legal_document_intelligence_platform.db.base import (
    Base,
    IdMixin,
    TenantMixin,
    TimestampMixin,
)

EMBEDDING_DIMENSIONS = 1024  # BAAI/bge-m3 (D-005)


class Role(StrEnum):
    PARTNER = "partner"
    ASSOCIATE = "associate"
    REVIEWER = "reviewer"
    ADMIN = "admin"


class MatterStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class Stage(StrEnum):
    NORMALIZE = "normalize"
    EXTRACT = "extract"
    PARSE = "parse"
    ENRICH = "enrich"
    INDEX = "index"


class StageStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


def enum_column(enum_class: type[StrEnum]) -> Enum:
    """Stored as text with a CHECK constraint. Native Postgres enums are painful to change."""
    return Enum(
        enum_class,
        name=enum_class.__name__.lower(),
        native_enum=False,
        length=20,
        create_constraint=True,
        values_callable=lambda members: [member.value for member in members],
    )


# --- Firms and people -------------------------------------------------------------


class Tenant(IdMixin, TimestampMixin, Base):
    """A law firm. The only firm-level table without tenant_id: its id is the tenant."""

    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(Text)
    slug: Mapped[str] = mapped_column(Text, unique=True)


class User(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email"),
        UniqueConstraint("tenant_id", "id"),  # target for composite foreign keys
    )

    email: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[Role] = mapped_column(enum_column(Role))
    is_active: Mapped[bool] = mapped_column(server_default=sql_text("true"))


class Matter(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "matters"
    __table_args__ = (UniqueConstraint("tenant_id", "id"),)

    name: Mapped[str] = mapped_column(Text)
    client_name: Mapped[str | None] = mapped_column(Text)
    status: Mapped[MatterStatus] = mapped_column(
        enum_column(MatterStatus), server_default=MatterStatus.OPEN.value
    )


class MatterAccess(IdMixin, TenantMixin, TimestampMixin, Base):
    """Ethical walls: a row means this user must not see this matter (a deny list)."""

    __tablename__ = "matter_access"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "matter_id"], ["matters.tenant_id", "matters.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"
        ),
        UniqueConstraint("tenant_id", "matter_id", "user_id"),
    )

    matter_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    reason: Mapped[str | None] = mapped_column(Text)


# --- Documents and what we extract from them ----------------------------------------


class Document(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "matter_id"], ["matters.tenant_id", "matters.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "uploaded_by_id"],
            ["users.tenant_id", "users.id"],
            # Null only this column: tenant_id is part of the key and must stay.
            ondelete="SET NULL (uploaded_by_id)",
        ),
        UniqueConstraint("tenant_id", "sha256"),  # the same file is stored once per firm
        UniqueConstraint("tenant_id", "matter_id", "id"),  # target for child tables
        Index("ix_documents_tenant_id_matter_id", "tenant_id", "matter_id"),
    )

    matter_id: Mapped[uuid.UUID]
    uploaded_by_id: Mapped[uuid.UUID | None]
    filename: Mapped[str] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(Text)
    storage_key: Mapped[str] = mapped_column(Text)
    status: Mapped[DocumentStatus] = mapped_column(
        enum_column(DocumentStatus), server_default=DocumentStatus.UPLOADED.value
    )
    page_count: Mapped[int | None]
    doc_type: Mapped[str | None] = mapped_column(Text)


def _document_fk() -> ForeignKeyConstraint:
    """A child row must belong to a document of the same tenant AND the same matter."""
    return ForeignKeyConstraint(
        ["tenant_id", "matter_id", "document_id"],
        ["documents.tenant_id", "documents.matter_id", "documents.id"],
        ondelete="CASCADE",
    )


class DocumentStage(IdMixin, TenantMixin, Base):
    """Progress of one pipeline stage for one document, so the pipeline can resume."""

    __tablename__ = "document_stages"
    __table_args__ = (_document_fk(), UniqueConstraint("document_id", "stage"))

    matter_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    stage: Mapped[Stage] = mapped_column(enum_column(Stage))
    status: Mapped[StageStatus] = mapped_column(
        enum_column(StageStatus), server_default=StageStatus.PENDING.value
    )
    attempts: Mapped[int] = mapped_column(server_default=sql_text("0"))
    error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Page(IdMixin, TenantMixin, Base):
    __tablename__ = "pages"
    __table_args__ = (
        _document_fk(),
        UniqueConstraint("document_id", "page_no"),
        CheckConstraint("page_no >= 1", name="page_no_positive"),
        Index("ix_pages_tenant_id_matter_id", "tenant_id", "matter_id"),
    )

    matter_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    page_no: Mapped[int]  # 1-based, as a reader counts
    is_scanned: Mapped[bool]
    width: Mapped[float | None] = mapped_column(Float)  # PDF points
    height: Mapped[float | None] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text, server_default="")
    # [{"t": "word", "x0": .., "y0": .., "x1": .., "y1": .., "conf": ..}, ...]
    words: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=sql_text("'[]'"))
    min_ocr_conf: Mapped[float | None] = mapped_column(Float)
    image_key: Mapped[str | None] = mapped_column(Text)


class Chunk(IdMixin, TenantMixin, Base):
    """One clause (or part of one): the unit that search finds and citations point to."""

    __tablename__ = "chunks"
    __table_args__ = (
        _document_fk(),
        UniqueConstraint("document_id", "position"),
        UniqueConstraint("tenant_id", "matter_id", "id"),  # target for definitions, cross_refs
        CheckConstraint("page_start <= page_end", name="page_order"),
        Index("ix_chunks_tenant_id_matter_id", "tenant_id", "matter_id"),
        Index("ix_chunks_tsv_en", "tsv_en", postgresql_using="gin"),
        Index("ix_chunks_tsv_simple", "tsv_simple", postgresql_using="gin"),
        # Approximate nearest-neighbour search by cosine distance.
        Index(
            "ix_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    matter_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    position: Mapped[int]  # order within the document
    clause_path: Mapped[str | None] = mapped_column(Text)  # e.g. "14.2"
    heading: Mapped[str | None] = mapped_column(Text)
    header_text: Mapped[str] = mapped_column(Text)  # "title | parties | Clause 14.2 | pp. 3-4"
    text: Mapped[str] = mapped_column(Text)
    page_start: Mapped[int]
    page_end: Mapped[int]
    bboxes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=sql_text("'[]'"))
    # Search vectors are computed by Postgres, so they can never go stale or be forgotten.
    # 'english' stems words; 'simple' does not, which suits Hindi and other tokens.
    tsv_en: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', header_text || ' ' || text)", persisted=True),
    )
    tsv_simple: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', header_text || ' ' || text)", persisted=True),
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embed_model: Mapped[str | None] = mapped_column(Text)  # vectors from different models differ


class Definition(IdMixin, TenantMixin, Base):
    """A defined term, e.g. "Affiliate" means ..., attached to prompts at question time."""

    __tablename__ = "definitions"
    __table_args__ = (
        _document_fk(),
        ForeignKeyConstraint(
            ["tenant_id", "matter_id", "chunk_id"],
            ["chunks.tenant_id", "chunks.matter_id", "chunks.id"],
            ondelete="SET NULL (chunk_id)",
        ),
    )

    matter_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    chunk_id: Mapped[uuid.UUID | None]
    term: Mapped[str] = mapped_column(Text)
    definition_text: Mapped[str] = mapped_column(Text)


class CrossRef(IdMixin, TenantMixin, Base):
    """A mention such as "subject to Clause 9", resolved to the chunk it points at if found."""

    __tablename__ = "cross_refs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "matter_id", "from_chunk_id"],
            ["chunks.tenant_id", "chunks.matter_id", "chunks.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "matter_id", "to_chunk_id"],
            ["chunks.tenant_id", "chunks.matter_id", "chunks.id"],
            ondelete="SET NULL (to_chunk_id)",
        ),
    )

    matter_id: Mapped[uuid.UUID]
    from_chunk_id: Mapped[uuid.UUID]
    to_chunk_id: Mapped[uuid.UUID | None]
    ref_text: Mapped[str] = mapped_column(Text)


# --- Records of what the system did -------------------------------------------------


class LlmCall(IdMixin, TenantMixin, Base):
    """Every model call, so any answer can be reproduced and costs can be summed.

    matter_id and document_id are plain columns, not foreign keys: the log must outlive
    row deletions, and matter deletion (Phase 4) removes these rows by matter_id.
    """

    __tablename__ = "llm_calls"
    __table_args__ = (Index("ix_llm_calls_tenant_id_created_at", "tenant_id", "created_at"),)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    matter_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    document_id: Mapped[uuid.UUID | None]
    task: Mapped[str] = mapped_column(Text)  # e.g. "chat_answer", "extract_group"
    tier: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    prompt_template: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    prompt_hash: Mapped[str] = mapped_column(Text)
    prompt: Mapped[str] = mapped_column(Text)
    retrieved_chunk_ids: Mapped[list[str]] = mapped_column(JSONB, server_default=sql_text("'[]'"))
    output: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="ok")
    error: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    # 8 decimals: one small call costs about $0.00006, and 6 decimals rounded it by up to 1%.
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 8))


class AuditLog(IdMixin, TenantMixin, Base):
    """Who did what, when. Append-only: the app role may INSERT and SELECT, nothing else."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_tenant_id_created_at", "tenant_id", "created_at"),)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    user_id: Mapped[uuid.UUID | None]  # no foreign key: the record outlives the user
    action: Mapped[str] = mapped_column(Text)  # e.g. "document.upload", "chat.question"
    object_type: Mapped[str | None] = mapped_column(Text)
    object_id: Mapped[uuid.UUID | None]
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'"))
